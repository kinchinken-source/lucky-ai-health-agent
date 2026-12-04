"""Narrow v1 corpus scope guard; not a comprehensive medical safety classifier."""
import re

def outside_scope(query):
    if re.search(r'诊断|处方|开药|药物剂量|安眠药|治疗糖尿病|缺乏.*(叶酸|维生素)|叶酸.*缺乏|营养素计算',query):
        return True
    from backend.rag.corpus import core_enabled
    if core_enabled():
        # The V1 positive-word whitelist described a 14-chunk collection, not
        # all scientific topics. An expanded corpus must actually be searched.
        # The existing explicit out-of-product request guard above is retained.
        return False
    return not re.search(r'饮食|膳食|营养|吃|食物|水果|蔬菜|糖|盐|纤维|全谷|豆|运动|活动|步|锻炼|力量|肌肉|睡|休息|咖啡|作息|屏幕|电子设备|饮水|补水|蛋白|抗阻|训练|增肌|热身|拉伸|diet|food|sleep|exercise|activity|strength|resistance|training|hypertrophy|protein|hydration|warm.up|cool.down|wholegrain|PubMed|Europe.?PMC',query,re.I)
