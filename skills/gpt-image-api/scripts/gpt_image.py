import argparse
import base64
from contextlib import ExitStack
from io import BytesIO
import json
from pathlib import Path
import sys

import httpx
from openai import OpenAI
from PIL import Image


def save_image(item, output):
    if item.get('b64_json'):
        raw = base64.b64decode(item['b64_json'])
    elif item.get('url'):
        with httpx.Client(timeout=120, follow_redirects=True) as client:
            response = client.get(item['url'])
            response.raise_for_status()
            raw = response.content
    else:
        raise ValueError('响应中没有 b64_json 或 url 图片字段')
    image = Image.open(BytesIO(raw))
    image.load()
    image.save(output, format='PNG')
    print(json.dumps({'output': str(output.resolve()), 'size': image.size,
                      'mode': image.mode}, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description='兼容图片链接和 base64 返回格式的 GPT Image 调用入口')
    parser.add_argument('mode', choices=['generate', 'edit', 'recover'])
    parser.add_argument('--image', action='append', default=[])
    parser.add_argument('--prompt-file')
    parser.add_argument('--model', default='gpt-image-2')
    parser.add_argument('--size', default='1024x1024')
    parser.add_argument('--quality', choices=['low', 'medium', 'high', 'auto'], default='high')
    parser.add_argument('--out', required=True)
    parser.add_argument('--response-json', required=True,
                        help='保存完整返回结果；下载失败后可用 recover 恢复，无需重新生成')
    args = parser.parse_args()
    output, response_path = Path(args.out), Path(args.response_json)
    if output.exists():
        parser.error('输出已存在，请使用新文件名')
    if args.mode != 'recover' and response_path.exists():
        parser.error('响应记录已存在；请使用 recover 恢复或指定新记录')
    output.parent.mkdir(parents=True, exist_ok=True)
    if args.mode == 'recover':
        result = json.loads(response_path.read_text())
    else:
        if not args.prompt_file:
            parser.error('需要 --prompt-file')
        prompt = Path(args.prompt_file).read_text().strip()
        request = dict(model=args.model, prompt=prompt, n=1,
                       size=args.size, quality=args.quality, output_format='png')
        client = OpenAI(timeout=300, max_retries=0)
        print('正在调用 ' + args.model, flush=True)
        with ExitStack() as stack:
            stack.enter_context(client)
            if args.mode == 'edit':
                if not args.image:
                    parser.error('edit 需要 --image')
                files = [stack.enter_context(open(path, 'rb')) for path in args.image]
                request['image'] = files[0] if len(files) == 1 else files
                result = client.images.edit(**request).model_dump(mode='json')
            else:
                result = client.images.generate(**request).model_dump(mode='json')
        # 先保存返回结果，让下载阶段失败时仍能恢复已有生成。
        response_path.parent.mkdir(parents=True, exist_ok=True)
        response_path.write_text(json.dumps(result, ensure_ascii=False))
        response_path.chmod(0o600)
    if not result.get('data'):
        raise ValueError('接口未返回图片数据；响应记录已保留')
    item = result['data'][0]
    print('图片返回格式：' + ('base64' if item.get('b64_json') else 'url'), flush=True)
    save_image(item, output)


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print('失败：' + str(error), file=sys.stderr)
        sys.exit(1)
