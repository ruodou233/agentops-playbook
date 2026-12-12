# filter.jq — 候选筛选（jq -f filter.jq --slurpfile pol ... --slurpfile tech ... --arg domainRe ... all.json）
# 输出 {hard, near, unscored}：
#   hard：|oneDayPriceChange| >= 0.08 且 volume24hr >= 10000（成交量够才算异动），按 |Δ|×成交量排序
#   near：|Δ| >= 0.05、未进 hard、且领域相关（官方标签，或 question/eventTitle/eventSlug 命中领域词）
#   unscored：oneDayPriceChange 缺失/不可数值化的市场（slug/question/eventTitle），
#             不参与数值筛选，供覆盖说明披露，防静默丢弃
# 规则：
#   数字容错——oneDayPriceChange 兼容数字字符串（API 类型漂移时不静默漏筛）；
#   文本字段 tostring 兜底——question/eventTitle/eventSlug 非字符串时不崩溃；
#   排除停盘钉死市场——volume24hr≈0 且价格钉在 0/1 附近；价格解析失败按"未钉死"保留。
#   排除体育赛事盘（sportsMarketType/gameStartTime 非空）和 24 小时内到期的盘（天气、单场等日内结算盘），
#   这类盘临近结算时价格本来就大幅跳动，不算异动。
($pol[0] | map(.slug)) as $polSlugs
| ($tech[0] | map(.slug)) as $techSlugs
| map(. + {oneDayPriceChange: ((.oneDayPriceChange | tonumber?) // null)})
| map(select(.oneDayPriceChange == null) | {slug, question, eventTitle}) as $unscored
| map(select(.oneDayPriceChange != null))
| map(select(.sportsMarketType == null and .gameStartTime == null))
| (now + 86400) as $soon
| map(select((try (.endDate | sub("\\.[0-9]+"; "") | fromdateiso8601) catch null) as $expiry
             | $expiry == null or $expiry > $soon))
| map(. + {absChange: (.oneDayPriceChange | if . < 0 then -. else . end)})
| map(select(.absChange >= 0.05))
| map(select(
    (((.volume24hr | tonumber?) // 0) >= 1)
    or ((try ((.outcomePrices // "[]")
          | if type == "string" then fromjson else . end
          | map(tonumber) | max) catch 0) < 0.99)
  ))
| map(. + {tagPolitics: (.slug as $s | $polSlugs | index($s) != null),
           tagTech:     (.slug as $s | $techSlugs | index($s) != null)})
| map(. + {domainHit: (.tagPolitics or .tagTech
           or ((.question // "") | tostring | test($domainRe))
           or ((.eventTitle // "") | tostring | test($domainRe))
           or ((.eventSlug // "") | tostring | test($domainRe)))})
| map(. + {vol24: ((.volume24hr | tonumber?) // 0)})
| map(. + {isHard: (.absChange >= 0.08 and .vol24 >= 10000)})
| sort_by(-.absChange)
| {hard: (map(select(.isHard)) | sort_by(-(.absChange * .vol24))),
   near: map(select((.isHard | not) and .domainHit)),
   unscored: $unscored}
