from html import escape

def page(path,cfg,configured):
 title={'/access/setup':'设置你的 Lucky 密码','/access/login':'登录 Lucky','/access/account':'账户与隐私','/access/review':'健康建议人工核对'}[path]
 if path in ('/access/setup','/access/login'):
  body='<p>专用单用户环境，只允许本人操作。密码不会作为模型输入。聊天和规划会把必要的档案、偏好及记录发给现有 DeepSeek 服务，并使用该账户余额；文献查询会发送研究关键词。</p>'
  if path=='/access/login' and not configured:body+='<p>首次使用请打开服务器 private/setup-link.txt 中的专属链接。链接过期可用启动工具重新生成。</p>'
  body+='<form id="login"><label>密码<input type="password" name="password" required autocomplete="'+('new-password' if path.endswith('setup') else 'current-password')+'" minlength="12" maxlength="256"></label><button>设置并进入 Lucky</button></form>' if path.endswith('setup') else '<form id="login"><label>密码<input type="password" name="password" required autocomplete="current-password" maxlength="256"></label><button>登录</button></form>'
 elif path=='/access/account':
  body='''<p>一个账户对应一份独立数据库；本环境不提供多租户注册。健康和 Memory 不会共享给其他实例。退出后已接受的任务仍会继续，请先在任务进度中取消不需要的任务。</p>
  <section><h2>账户</h2><form id="password"><label>原密码<input type="password" name="old_password" autocomplete="current-password" required></label><label>新密码<input type="password" name="password" autocomplete="new-password" minlength="12" maxlength="256" required></label><button>修改密码并注销其他会话</button></form><button id="logout">退出登录</button></section>
  <section><h2>我的数据</h2><p>可在 Lucky 的健康、餐食、训练和记忆页面查看与修改。餐食撤回和 Memory 删除保留操作轨迹；旧对话、计划快照和备份可能仍有副本，不会声称已经彻底擦除。</p><button id="export">下载本人数据（含私人记录，请勿公开分享）</button>
  <form id="delete-health"><label>删除当前健康记录的日期<input name="date" type="date" required></label><label><input type="checkbox" name="confirm_source_only" required>我知道这只删除当前源记录，历史快照和备份仍可能保留副本</label><button>删除所选日源记录</button></form>
  <details><summary>如何彻底清除本环境</summary><p>在服务器停止本环境后，使用 lucky-release erase。该操作会删除本环境的健康、Memory、聊天、计划、Checkpoint和日志。可另选包括本环境备份；已下载或交给外部服务的数据无法从这里撤回。命令需核对实例编号，不会触碰原正式数据库。</p></details></section>
  <section><h2>运维状态</h2><button id="status">刷新状态</button><pre id="status-output"></pre><p>备份、恢复和版本回滚由服务器启动工具执行，会短暂暂停本环境。备份已加密，恢复后所有会话失效。</p></section>'''
  if cfg.synthetic:body+='<section><h2>合成演示时钟</h2><p>只推进本实例的虚构业务日期，不修改系统时间。</p><button id="advance">推进一天</button></section>'
 else:
  body='''<p>样本来自 V2.6 真实模型合成任务，按来源与约束抽样。逐项核对建议、来源人群、引用支持范围和缺口。这里的个人阅读核对不会批准健康计划，也不代表专业医学审核。</p><p id="review-count"></p><label>筛选<select id="review-filter"><option value="all">全部</option><option value="pending">待核对</option><option value="activity">活动</option><option value="nutrition">营养</option></select></label><div id="samples"></div>'''
 return '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+title+'</title><link rel="stylesheet" href="/access/style.css"></head><body data-page="'+escape(path)+'"><header><a href="/">打开 Lucky</a><a href="/access/account">账户与隐私</a><a href="/access/review">建议审核</a></header><main><h1>'+title+'</h1><p id="message" role="status"></p>'+body+'</main><script src="/access/client.js" defer></script></body></html>'
