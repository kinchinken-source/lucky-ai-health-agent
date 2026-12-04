"""Versioned product vocabulary. Entries are choices, not validated prescriptions."""
VERSION = 'catalog-v1'
INGREDIENTS = {
    'peanut': ('花生', {'peanut'}), 'milk': ('牛奶', {'milk'}),
    'egg': ('鸡蛋', {'egg'}), 'wheat': ('小麦', {'wheat'}),
    'seafood': ('海鲜', {'seafood'}), 'tree_nut': ('树坚果', {'tree_nut'}),
    'beef': ('牛肉', set()), 'vegetables': ('蔬菜', set()),
}
# All recipes/components must be enumerated; unknown IDs never mean allergen-free.
CATALOG = {
    'easy_walk': dict(title='舒适步行', action_type='activity', tags=['walk'], equipment=[], topic='activity', instruction='在舒适范围内步行；所有准备与结束时间计入槽位，随时可以停止。'),
    'mobility': dict(title='轻缓活动', action_type='activity', tags=['mobility'], equipment=[], topic='activity', instruction='选择已熟悉的轻缓活动，不增加动作剂量；不适立即停止。'),
    'strength_beginner': dict(title='基础力量习惯', action_type='activity', tags=['strength'], equipment=[], topic='activity', instruction='仅选择本人熟悉并经审阅的自重活动，准备与放松计入槽位；不适停止。'),
    'jumping_jack': dict(title='开合跳（需审阅）', action_type='activity', tags=['jump'], equipment=[], topic='activity', instruction='跳跃活动须另行审阅个人适宜性；不适停止。'),
    'burpee': dict(title='波比跳（需审阅）', action_type='activity', tags=['jump','burpee'], equipment=[], topic='activity', instruction='此活动涉及跳跃，须审阅个人适宜性；不适停止。'),
    'inspect_label': dict(title='检查食品标签',action_type='inspect_label',tags=[],equipment=[],topic='nutrition',instruction='只检查现有食品标签中是否标注{food}；不推荐或摄入该食物，所需时间计入槽位。'),
    'recommend_food': dict(title='食品选择待审阅',action_type='recommend_food',tags=[],equipment=[],topic='nutrition',instruction='候选食物为{food}，经限制与适宜性审阅后再作选择；不构成摄入处方。'),
    'consume_food': dict(title='饮食行为待审阅',action_type='consume_food',tags=[],equipment=[],topic='nutrition',instruction='关于{food}的摄入建议须审阅个人适宜性；没有剂量或治疗建议。'),
    'avoid_food': dict(title='避免指定食物',action_type='avoid_food',tags=[],equipment=[],topic='nutrition',instruction='按用户限制避免{food}；仅核对现有安排，不建议尝试摄入。'),
}
REASONS = {'time_fit':'安排在确认的时间预算内。','preference':'供用户对照偏好审阅。',
           'constraint_check':'用于核对已有约束。','general_principle':'参考一般原则，具体安排仍需审阅。',
           'reduced_load':'根据已记录的跳过情况减少产品工作量。'}
