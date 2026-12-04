"""Conservative token estimate, not the provider's final settlement."""
from datetime import datetime,timezone
from zoneinfo import ZoneInfo

SOURCE='https://api-docs.deepseek.com/zh-cn/quick_start/pricing/'
VERSION='deepseek-flash-2026-11-10'


def estimate_cost(usage,now=None):
    prompt,completion=usage['prompt_tokens'],usage['completion_tokens']
    hit=usage.get('prompt_cache_hit_tokens',(usage.get('prompt_tokens_details') or {}).get('cached_tokens',0))
    if type(hit)is not int or not 0<=hit<=prompt:hit=0
    local=(now or datetime.now(timezone.utc)).astimezone(ZoneInfo('Asia/Shanghai'))
    peak=local.weekday()<5 and (9<=local.hour<12 or 14<=local.hour<18)
    rates=(.04,2,8) if peak else (.02,1,4)
    return (hit*rates[0]+(prompt-hit)*rates[1]+completion*rates[2])/1000000
