"""Conservative, explainable data-minimization guard, not an answer template.

Only explicit questions about remembered personal preferences are restricted.
Mixed, ambiguous and data queries keep the existing tool policy. This classifier
is intentionally narrow; its false positives/negatives belong in evaluation.
"""
import re

BUSINESS = ('步','卡路里','kcal','睡了','睡眠时长','健康','记录','数据','金币','背包',
            '任务','等级','进度','下一站','旅行','宠物','今天','今日','最近7','最近七',
            '建议','指南','资料','多少','能量','消耗','分析','计划','怎么','如何','应该','适合','推荐','结合','制定')

def tool_policy(question,enabled=True):
    explicit=bool(re.search(r'(?:我|记得).*(?:偏好|喜欢)|(?:偏好|喜欢).*(?:什么|哪个|哪种)',question))
    if enabled and explicit and not any(word.lower() in question.lower() for word in BUSINESS):
        return 'memory_only'
    return 'default'
