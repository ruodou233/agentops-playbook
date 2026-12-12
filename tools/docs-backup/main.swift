// docs-backup：监听 ~/Documents，文件一保存就把文档和代码提交到独立备份仓库，并定时推送到私有远端。
// 用独立 GIT_DIR 和底层命令写索引，不碰各项目自己的 .git、暂存区和历史；嵌套仓库与非 Git 目录一视同仁。

import CoreServices
import Foundation

let fm = FileManager.default
let home = fm.homeDirectoryForCurrentUser.path
let docsRoot = URL(fileURLWithPath: home + "/Documents").resolvingSymlinksInPath().path
let gitDir = home + "/.documents-backup.git"
// 更大的多半是打包出来的单文件网页或数据，每改一次就整份进历史
let maxBytes = 10 * 1024 * 1024
let pushInterval = 60.0

let wantedExts: Set<String> = [
    // 文档
    "md", "markdown", "mdx", "txt", "rtf", "tex", "bib", "org", "rst", "adoc",
    "doc", "docx", "odt", "pages", "ppt", "pptx", "key", "odp", "xls", "xlsx", "numbers", "ods",
    "csv", "tsv", "pdf", "epub",
    // 代码与配置
    "html", "htm", "css", "scss", "sass", "less", "js", "mjs", "cjs", "ts", "mts", "cts", "tsx", "jsx",
    "vue", "svelte", "astro", "json", "json5", "jsonc", "yaml", "yml", "toml", "ini", "cfg", "conf",
    "xml", "plist", "svg", "py", "ipynb", "sh", "bash", "zsh", "fish", "ps1", "bat",
    "swift", "m", "mm", "h", "c", "cc", "cpp", "hpp", "cs", "go", "rs", "java", "kt", "kts", "scala",
    "rb", "php", "lua", "r", "jl", "dart", "sql", "graphql", "proto", "gradle", "cmake", "glsl", "frag", "vert",
]
let wantedNames: Set<String> = [
    "Makefile", "Dockerfile", "Justfile", "Gemfile", "Brewfile", ".gitignore", ".gitattributes", ".editorconfig",
]

func log(_ s: String) {
    let ts = ISO8601DateFormatter.string(from: Date(), timeZone: .current, formatOptions: [.withInternetDateTime])
    print("\(ts) \(s)")
    fflush(stdout)
}

// launchd 以追加方式一直开着日志，改名会让它接着写进旧文件，所以超过 1MB 时复制成 .1 再清空
func rotateLog() {
    let path = home + "/Library/Logs/AgentOps/docs-backup.log"
    guard let size = (try? fm.attributesOfItem(atPath: path))?[.size] as? Int, size > 1_000_000 else { return }
    try? fm.removeItem(atPath: path + ".1")
    try? fm.copyItem(atPath: path, toPath: path + ".1")
    truncate(path, 0)
}

// MARK: 排除规则（exclude.txt）
// 以 / 开头：相对 Documents 的路径，可用 * 通配一层目录，匹配到的目录整个排除；
// 以 / 结尾：任意层级的目录名（可通配）；其余：文件名通配。
struct Rules {
    var paths: [String] = []
    var dirNames: [String] = []
    var globs: [String] = []

    init(file: String) {
        let text = (try? String(contentsOfFile: file, encoding: .utf8)) ?? ""
        for raw in text.split(separator: "\n") {
            let l = raw.trimmingCharacters(in: .whitespaces)
            if l.isEmpty || l.hasPrefix("#") { continue }
            if l.hasPrefix("/") {
                var p = String(l.dropFirst())
                while p.hasSuffix("/") { p.removeLast() }
                paths.append(p)
            } else if l.hasSuffix("/") {
                dirNames.append(String(l.dropLast()))
            } else {
                globs.append(l)
            }
        }
    }

    /// rel 本身或它的某一级上层目录命中路径规则
    func underExcludedPath(_ rel: String) -> Bool {
        paths.contains { fnmatch($0, rel, FNM_PATHNAME | FNM_LEADING_DIR) == 0 }
    }

    func dirNameExcluded(_ name: String) -> Bool {
        dirNames.contains { fnmatch($0, name, 0) == 0 }
    }

    func dirExcluded(_ rel: String) -> Bool {
        underExcludedPath(rel) || dirNameExcluded((rel as NSString).lastPathComponent)
    }

    func fileWanted(_ rel: String) -> Bool {
        let comps = rel.split(separator: "/").map(String.init)
        let name = comps.last ?? ""
        if underExcludedPath(rel) { return false }
        if comps.dropLast().contains(where: dirNameExcluded) { return false }
        if globs.contains(where: { fnmatch($0, name, 0) == 0 }) { return false }
        if wantedNames.contains(name) { return true }
        let ext = (name as NSString).pathExtension.lowercased()
        return !ext.isEmpty && wantedExts.contains(ext)
    }
}

// MARK: 根目录：Documents 本身，加上 Documents 顶层指向别处的目录软链接（如 AgentOps）
struct Root {
    let prefix: String  // 备份仓库里的路径前缀，"" 或 "AgentOps/"
    let path: String  // 磁盘上的真实路径
}

func discoverRoots() -> [Root] {
    var roots = [Root(prefix: "", path: docsRoot)]
    for name in (try? fm.contentsOfDirectory(atPath: docsRoot)) ?? [] {
        let p = docsRoot + "/" + name
        guard (try? fm.destinationOfSymbolicLink(atPath: p)) != nil else { continue }
        let real = URL(fileURLWithPath: p).resolvingSymlinksInPath().path
        var isDir: ObjCBool = false
        if fm.fileExists(atPath: real, isDirectory: &isDir), isDir.boolValue, !real.hasPrefix(docsRoot + "/") {
            roots.append(Root(prefix: name + "/", path: real))
        }
    }
    return roots.sorted { $0.path.count > $1.path.count }
}

// MARK: git
@discardableResult
func git(_ args: [String], input: String? = nil, quietErrors: Bool = false) -> (code: Int32, out: String) {
    let p = Process()
    p.executableURL = URL(fileURLWithPath: "/usr/bin/git")
    p.arguments = args
    var env = ProcessInfo.processInfo.environment
    env["GIT_DIR"] = gitDir
    for k in ["GIT_AUTHOR", "GIT_COMMITTER"] {
        env[k + "_NAME"] = "docs-backup"
        env[k + "_EMAIL"] = "docs-backup@localhost"
    }
    p.environment = env
    let out = Pipe()
    p.standardOutput = out
    // 推送的网络报错由调用方汇总记录，不逐条进日志
    if quietErrors { p.standardError = FileHandle.nullDevice }
    let inPipe = Pipe()
    if input != nil { p.standardInput = inPipe }
    do { try p.run() } catch {
        log("git 启动失败：\(error)")
        return (-1, "")
    }
    if let s = input {
        // 另起线程写入，避免大批量输入时与输出互相堵塞
        DispatchQueue.global().async {
            inPipe.fileHandleForWriting.write(s.data(using: .utf8)!)
            try? inPipe.fileHandleForWriting.close()
        }
    }
    let data = out.fileHandleForReading.readDataToEndOfFile()
    p.waitUntilExit()
    return (p.terminationStatus, String(data: data, encoding: .utf8) ?? "")
}

// MARK: 同步
final class Backup {
    let rules: Rules
    var roots: [Root]
    var tracked = Set<String>()

    init(rules: Rules) {
        self.rules = rules
        roots = discoverRoots()
        let ls = git(["ls-files", "-z"]).out
        tracked = Set(ls.split(separator: "\0").map(String.init))
    }

    func relPath(_ abs: String) -> String? {
        for r in roots {
            if abs == r.path { return r.prefix.isEmpty ? "" : String(r.prefix.dropLast()) }
            if abs.hasPrefix(r.path + "/") { return r.prefix + String(abs.dropFirst(r.path.count + 1)) }
        }
        return nil
    }

    func absPath(_ rel: String) -> String {
        for r in roots where !r.prefix.isEmpty && (rel + "/").hasPrefix(r.prefix) {
            let sub = String((rel + "/").dropFirst(r.prefix.count).dropLast())
            return sub.isEmpty ? r.path : r.path + "/" + sub
        }
        return rel.isEmpty ? docsRoot : docsRoot + "/" + rel
    }

    /// 走一遍目录，返回应备份的文件（相对路径）
    func walk(_ rel: String) -> [String] {
        var result: [String] = []
        let base = absPath(rel)
        let keys: [URLResourceKey] = [.isDirectoryKey, .isSymbolicLinkKey, .isRegularFileKey, .fileSizeKey]
        guard let e = fm.enumerator(at: URL(fileURLWithPath: base), includingPropertiesForKeys: keys,
                                    options: [], errorHandler: { _, _ in true }) else { return [] }
        for case let url as URL in e {
            guard let v = try? url.resourceValues(forKeys: Set(keys)) else { continue }
            let sub = String(url.path.dropFirst(base.count + 1))
            let r = rel.isEmpty ? sub : rel + "/" + sub
            if v.isSymbolicLink == true { continue }
            if v.isDirectory == true {
                if rules.dirExcluded(r) { e.skipDescendants() }
                continue
            }
            if v.isRegularFile == true, rules.fileWanted(r) {
                if (v.fileSize ?? 0) <= maxBytes { result.append(r) } else { log("超过 10MB，未进 Git：\(r)") }
            }
        }
        return result
    }

    /// 把一批变化的路径（文件或目录，存在或已删除）同步进索引并提交
    func sync(_ absPaths: [String]) {
        var add = Set<String>()
        var remove = Set<String>()
        for abs in absPaths {
            guard let rel = relPath(abs) else { continue }
            let prefix = rel.isEmpty ? "" : rel + "/"
            var isDir: ObjCBool = false
            let exists = fm.fileExists(atPath: abs, isDirectory: &isDir)
            if exists && isDir.boolValue {
                if !rel.isEmpty && rules.dirExcluded(rel) { continue }
                let found = Set(walk(rel))
                add.formUnion(found)
                remove.formUnion(tracked.filter { $0.hasPrefix(prefix) && !found.contains($0) })
            } else if exists, rules.fileWanted(rel) {
                // 超过上限的文件保留上一个备份版本，不记成删除
                if ((try? fm.attributesOfItem(atPath: abs)[.size] as? Int) ?? 0) <= maxBytes {
                    add.insert(rel)
                } else {
                    log("超过 10MB，未进 Git：\(rel)")
                }
            } else {
                if tracked.contains(rel) { remove.insert(rel) }
                remove.formUnion(tracked.filter { $0.hasPrefix(prefix) && !prefix.isEmpty })
            }
        }
        remove.subtract(add)
        if add.isEmpty && remove.isEmpty { return }

        var lines: [String] = []
        let addList = add.sorted().filter { !$0.contains("\n") }
        if !addList.isEmpty {
            let shas = git(["hash-object", "-w", "--stdin-paths"], input: addList.map(absPath).joined(separator: "\n") + "\n")
                .out.split(separator: "\n").map(String.init)
            if shas.count == addList.count {
                for (rel, sha) in zip(addList, shas) {
                    let mode = fm.isExecutableFile(atPath: absPath(rel)) ? "100755" : "100644"
                    lines.append("\(mode) \(sha)\t\(rel)")
                }
            } else {
                // 文件在读的过程中被删或改名，逐个重试，跳过读不到的
                for rel in addList {
                    let r = git(["hash-object", "-w", "--", absPath(rel)])
                    guard r.code == 0 else { continue }
                    let mode = fm.isExecutableFile(atPath: absPath(rel)) ? "100755" : "100644"
                    lines.append("\(mode) \(r.out.trimmingCharacters(in: .whitespacesAndNewlines))\t\(rel)")
                }
            }
        }
        for rel in remove.sorted() {
            lines.append("0 0000000000000000000000000000000000000000\t\(rel)")
        }
        git(["update-index", "--index-info"], input: lines.joined(separator: "\n") + "\n")
        tracked.formUnion(addList)
        tracked.subtract(remove)
        commit(changed: addList + remove.sorted())
    }

    func commit(changed: [String]) {
        let tree = git(["write-tree"]).out.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !tree.isEmpty else { return }
        let head = git(["rev-parse", "-q", "--verify", "refs/heads/main"]).out.trimmingCharacters(in: .whitespacesAndNewlines)
        if !head.isEmpty,
           git(["rev-parse", "main^{tree}"]).out.trimmingCharacters(in: .whitespacesAndNewlines) == tree { return }
        var msg = "autosave: \(changed.count) 个文件\n\n" + changed.prefix(30).joined(separator: "\n")
        if changed.count > 30 { msg += "\n…" }
        var args = ["commit-tree", tree, "-m", msg]
        if !head.isEmpty { args += ["-p", head] }
        let c = git(args).out.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !c.isEmpty else { log("提交失败"); return }
        git(["update-ref", "refs/heads/main", c])
        log("提交 \(c.prefix(8))：\(changed.count) 个文件")
    }
}

// MARK: 入口
var args = CommandLine.arguments.dropFirst()
var excludeFile = ""
var dryRun = false
while let a = args.popFirst() {
    if a == "--exclude", let f = args.popFirst() { excludeFile = f }
    if a == "--dry-run" { dryRun = true }
}
let rules = Rules(file: excludeFile)

if dryRun {
    // 只统计将被备份的文件，不写任何东西
    let b = Backup(rules: rules)
    var bySize: [String: Int] = [:]
    var n = 0
    var total = 0
    for r in b.roots {
        for rel in b.walk(r.prefix.isEmpty ? "" : String(r.prefix.dropLast())) {
            let size = (try? fm.attributesOfItem(atPath: b.absPath(rel))[.size] as? Int) ?? 0
            let top = rel.split(separator: "/").prefix(2).joined(separator: "/")
            bySize[top, default: 0] += size
            n += 1
            total += size
        }
    }
    print("文件数 \(n)，总计 \(total / 1_000_000) MB")
    for (k, v) in bySize.sorted(by: { $0.value > $1.value }).prefix(25) { print("\(v / 1_000_000) MB\t\(k)") }
    exit(0)
}

let backup = Backup(rules: rules)
let queue = DispatchQueue(label: "docs-backup")
log("启动：\(backup.roots.map(\.path))")

let callback: FSEventStreamCallback = { _, _, count, pathsPtr, flagsPtr, _ in
    let paths = Array((unsafeBitCast(pathsPtr, to: NSArray.self) as? [String] ?? []).prefix(count))
    let dropped = FSEventStreamEventFlags(kFSEventStreamEventFlagUserDropped | kFSEventStreamEventFlagKernelDropped)
    if (0..<count).contains(where: { flagsPtr[$0] & dropped != 0 }) {
        // 系统丢了事件，不知道漏了哪里，整体对账一次
        log("文件事件有丢失，全量对账")
        backup.sync(backup.roots.map(\.path))
    } else {
        // 带 MustScanSubDirs 的路径是目录，sync 会整棵子树对账
        backup.sync(paths)
    }
}
// 0.3 秒内对同一文件的多次写入只会留下最后一次
let flags = UInt32(kFSEventStreamCreateFlagFileEvents | kFSEventStreamCreateFlagUseCFTypes | kFSEventStreamCreateFlagWatchRoot)
guard let stream = FSEventStreamCreate(nil, callback, nil, backup.roots.map(\.path) as CFArray,
                                       FSEventStreamEventId(kFSEventStreamEventIdSinceNow), 0.3, flags) else {
    log("无法创建文件监听")
    exit(1)
}
FSEventStreamSetDispatchQueue(stream, queue)
FSEventStreamStart(stream)
// 先开始监听再全量对账：对账期间的改动会排在后面处理，不会漏掉
queue.async { backup.sync(backup.roots.map(\.path)) }

// 推送在单独队列上跑，网络慢时不耽误本地提交
let pushTimer = DispatchSource.makeTimerSource(queue: DispatchQueue(label: "docs-backup.push"))
pushTimer.schedule(deadline: .now() + 5, repeating: pushInterval)
// GitHub 间歇连不上时下一分钟多半就好：连续失败满一小时才记一条，恢复时记一句断了多久
var pushFailingSince: Date?
var pushFailReported = false
pushTimer.setEventHandler {
    rotateLog()
    let rev = { (ref: String) in git(["rev-parse", "-q", "--verify", ref]).out.trimmingCharacters(in: .whitespacesAndNewlines) }
    let head = rev("refs/heads/main")
    guard !head.isEmpty, head != rev("refs/remotes/origin/main") else { return }
    if git(["push", "--quiet", "origin", "refs/heads/main:refs/heads/main"], quietErrors: true).code == 0 {
        if let since = pushFailingSince, pushFailReported {
            log("推送恢复，此前连续失败 \(Int(Date().timeIntervalSince(since) / 60)) 分钟")
        }
        pushFailingSince = nil
        pushFailReported = false
        log("已推送 \(head.prefix(8))")
        // 底层命令不会自动打包，松散对象攒多了既占地方又拖慢；没到阈值时这条命令几乎不花时间
        git(["gc", "--auto", "--quiet"])
    } else {
        let since = pushFailingSince ?? Date()
        pushFailingSince = since
        if !pushFailReported, Date().timeIntervalSince(since) >= 3600 {
            log("推送已连续失败一小时，仍在每分钟重试")
            pushFailReported = true
        }
    }
}
pushTimer.resume()
dispatchMain()
