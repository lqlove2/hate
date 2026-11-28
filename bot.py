import time
import requests
import asyncio
import threading
from flask import Flask
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, BotCommand
from telegram.ext import Application, CommandHandler, ContextTypes, CallbackQueryHandler

# ================= 配置区 =================
TELEGRAM_TOKEN = "9027538988:AAEhkXUZxgFbI-ZG896VDhUCiqbf43qeuHM" 

# ================= 🌟 授权名单 =================
AUTH_USERS = {
    8328782083: -1,    # 管理员/你自己 (永久)
    # 123456789: 1,    # 示例：给某用户授权 1 天
}

# ================= 核心预测算法常量 =================
ALL_TYPES = ['小双', '小单', '大双', '大单']
SEQUENCES = [
    [0, 3, 9, 12, 15, 18, 21, 24, 27],
    [1, 4, 7, 10, 13, 16, 19, 22, 25],
    [2, 5, 8, 11, 14, 17, 20, 23, 26]
]
RULES = {
    'same': {'小双': ['小双', '大双', '大单'], '小单': ['小单', '大单', '大双'],
             '大双': ['大双', '小双', '小单'], '大单': ['大单', '小单', '小双']},
    'diff': {'小双': ['小双', '小单', '大单'], '小单': ['小单', '小双', '大双'],
             '大双': ['大双', '大单', '小单'], '大单': ['大单', '大双', '小双']}
}
TYPE_NUMS = {
    '小双': [0, 2, 4, 6, 8, 10, 12],
    '小单': [1, 3, 5, 7, 9, 11, 13],
    '大双': [14, 16, 18, 20, 22, 24, 26],
    '大单': [15, 17, 19, 21, 23, 25, 27],
}
REVERSE_BUY_BOTH = True 

# ================= 核心函数 =================
def get_type_from_sum(s): return ('小' if s < 14 else '大') + ('双' if s % 2 == 0 else '单')
def mulberry32(seed):
    s = seed & 0xFFFFFFFF
    def _next():
        nonlocal s
        s = (s + 0x6D2B79F5) & 0xFFFFFFFF
        t = (s ^ (s >> 15)) * (s | 1) & 0xFFFFFFFF
        t = (t + ((t ^ (t >> 7)) * (t | 61) & 0xFFFFFFFF)) & 0xFFFFFFFF
        return ((t ^ (t >> 14)) & 0xFFFFFFFF) / 4294967296
    return _next
SEQ_CACHE = {}
def get_seq(n):
    if n in SEQ_CACHE: return SEQ_CACHE[n]
    v = [i for i, seq in enumerate(SEQUENCES) if n in seq]
    SEQ_CACHE[n] = v
    return v
def is_same_sequence(a, b): return any(x in get_seq(b) for x in get_seq(a))
def split_and_sum(num): return sum(int(c) for c in str(num) if c.isdigit())
def build_pool():
    all_ranges = []
    for i in range(0, 96):
        for j in range(i + 5, 101):
            all_ranges.append((round(i / 100, 2), round(j / 100, 2)))
    stride = len(all_ranges) / 777
    return [all_ranges[int(i * stride)] for i in range(777)]
POOL = build_pool()
RND_CACHE = {}
RND_STR_CACHE = {}
def get_rnd_val(expect):
    if expect not in RND_CACHE: RND_CACHE[expect] = mulberry32(int(expect))()
    return RND_CACHE[expect]
def get_rnd_str(expect, rng):
    key = (expect, rng)
    if key not in RND_STR_CACHE:
        mn, mx = rng
        RND_STR_CACHE[key] = f"{get_rnd_val(expect) * (mx - mn) + mn:.8f}"
    return RND_STR_CACHE[key]
def predict_kill(prev_expect, prev_sum, rng, rnd_val=None):
    if rnd_val is None: rnd_val = get_rnd_val(prev_expect)
    rnd_str = get_rnd_str(prev_expect, rng)
    product = round(float(rnd_str) * prev_sum, 3)
    final_type = get_type_from_sum(split_and_sum(product))
    dec = rnd_str.split('.')[1] if '.' in rnd_str else '00000000'
    same_seq = is_same_sequence(split_and_sum(dec[:3]), prev_sum)
    rules = RULES['same'][final_type] if same_seq else RULES['diff'][final_type]
    for t in ALL_TYPES:
        if t not in rules: return t
    return '小单'
def get_opposite(t): return {'小双': '大单', '小单': '大双', '大双': '小单', '大单': '小双'}.get(t, '小单')
def pick_two_nums(t, latest_sum):
    nums = TYPE_NUMS[t][:]
    nums.sort(key=lambda n: (abs(n - latest_sum), n))
    return nums[:2]
def evaluate_all(history):
    ln = min(100, len(history) - 1)
    results = []
    prev_list = [{'expect': history[i+1]['expect'], 'sum': history[i+1]['sum'], 'rndVal': get_rnd_val(history[i+1]['expect'])} for i in range(ln)]
    for r in range(len(POOL)):
        rng = POOL[r]; h10 = h30 = h50 = h100 = 0
        for i in range(ln):
            p = prev_list[i]
            kg = predict_kill(p['expect'], p['sum'], rng, p['rndVal'])
            hit = 1 if history[i]['type'] not in (kg, get_opposite(kg)) else 0
            h100 += hit; h50 += hit if i < 50 else 0; h30 += hit if i < 30 else 0; h10 += hit if i < 10 else 0
        results.append({'h10': h10, 'h30': h30, 'h50': h50, 'h100': h100})
    return results
def detect_env(evals, hist_len):
    sorted_e = sorted(evals, key=lambda x: -x['h50'])[:min(50, len(evals))]
    n = len(sorted_e)
    t10 = sum(e['h10'] for e in sorted_e) / n / min(10, hist_len)
    t30 = sum(e['h30'] for e in sorted_e) / n / min(30, hist_len)
    t50 = sum(e['h50'] for e in sorted_e) / n / min(50, hist_len)
    if t10 >= 0.75 or (t10 >= 0.70 and t10 >= t30): return 'strong'
    if t10 >= 0.65: return 'switching'
    if t10 < 0.60 and t50 >= 0.65: return 'declining'
    return 'chaos'
W = {'strong': {'w10': .45, 'w30': .30, 'w50': .15, 'w100': .10}, 'switching': {'w10': .25, 'w30': .30, 'w50': .30, 'w100': .15}, 'declining': {'w10': .15, 'w30': .25, 'w50': .30, 'w100': .30}, 'chaos': {'w10': .10, 'w30': .20, 'w50': .35, 'w100': .35}}
def pick_algo(evals, hist_len, cur_idx):
    env = detect_env(evals, hist_len); w = W[env]
    scores = [w['w10']*(e['h10']/min(10,hist_len)) + w['w30']*(e['h30']/min(30,hist_len)) + w['w50']*(e['h50']/min(50,hist_len)) + w['w100']*(e['h100']/min(100,hist_len)) for e in evals]
    best_idx = max(range(len(scores)), key=lambda i: scores[i])
    if 0 <= cur_idx < len(scores) and scores[best_idx] - scores[cur_idx] < 0.03: best_idx = cur_idx
    return best_idx, env, sorted(range(len(scores)), key=lambda i: -scores[i])[:5]
def top5_consensus(top5, latest):
    rnd = get_rnd_val(latest['expect'])
    kills = [predict_kill(latest['expect'], latest['sum'], POOL[i], rnd) for i in top5]
    cnt = {}
    for k in kills: cnt[k] = cnt.get(k, 0) + 1
    max_kill = max(cnt, key=cnt.get)
    return max_kill, cnt[max_kill]
def get_signal_level(env, consensus):
    if env == 'strong' and consensus >= 4: return '强信号'
    if env == 'strong' and consensus == 3: return '中信号'
    if env == 'switching' and consensus >= 4: return '中信号'
    if env == 'switching' and consensus >= 2: return '弱信号'
    if env == 'declining' and consensus >= 3: return '弱信号'
    return '兜底'
def fetch_history():
    try:
        resp = requests.get('https://jnd28.pw/api/kj', params={"limit": 200}, timeout=10).json()
        if resp.get("code") != 0: return []
        return [{'expect': str(it['qh']), 'sum': int(it['he']), 'type': it.get('zh') or get_type_from_sum(int(it['he']))} for it in reversed(resp.get("data", [])) if 'he' in it and 'qh' in it]
    except: return []

# ================= 授权时间管理系统 =================
AUTH_START_TIMES = {}
def check_user_auth(user_id):
    if user_id not in AUTH_USERS: return False
    days = AUTH_USERS[user_id]
    if days == -1: return True
    if user_id not in AUTH_START_TIMES: AUTH_START_TIMES[user_id] = time.time()
    return time.time() <= AUTH_START_TIMES[user_id] + (days * 86400)
def get_remain_time(user_id):
    if user_id not in AUTH_USERS: return "未授权"
    days = AUTH_USERS[user_id]
    if days == -1: return "永久"
    if user_id not in AUTH_START_TIMES: AUTH_START_TIMES[user_id] = time.time()
    left = (AUTH_START_TIMES[user_id] + (days * 86400)) - time.time()
    if left <= 0: return "已过期"
    d, h = int(left // 86400), int((left % 86400) // 3600)
    return f"{d}天{h}小时" if d > 0 else f"{h}小时"

# ================= 预测处理与统计 =================
stat_total = stat_hit = rev_total = rev_hit = 0
cur_algo_idx = -1
last_was_reverse = False
latest_result = None

def process_prediction(history):
    global cur_algo_idx, stat_total, stat_hit, rev_total, rev_hit, last_was_reverse
    if len(history) < 2: return None
    evals = evaluate_all(history)
    hist_len = min(100, len(history) - 1)
    best_idx, env, top5 = pick_algo(evals, hist_len, cur_algo_idx)
    h10 = evals[best_idx]['h10'] / min(10, hist_len)
    h30 = evals[best_idx]['h30'] / min(30, hist_len)
    h50 = evals[best_idx]['h50'] / min(50, hist_len)
    if cur_algo_idx != -1:
        kg = predict_kill(history[1]['expect'], history[1]['sum'], POOL[cur_algo_idx])
        kill2 = get_opposite(kg)
        if last_was_reverse:
            hit_flag = history[0]['type'] in (kg, kill2) if REVERSE_BUY_BOTH else (history[0]['type'] == kg)
            rev_total += 1; rev_hit += 1 if hit_flag else 0
        else:
            hit_flag = history[0]['type'] not in (kg, kill2)
            stat_total += 1; stat_hit += 1 if hit_flag else 0
    cur_algo_idx = best_idx
    max_kill, max_count = top5_consensus(top5, history[0])
    opp_kill = get_opposite(max_kill)
    normal_remain = [t for t in ALL_TYPES if t not in (max_kill, opp_kill)]
    is_reverse = env in ['declining', 'chaos']
    final_dual = ([max_kill, opp_kill] if REVERSE_BUY_BOTH else [max_kill]) if is_reverse else normal_remain
    latest_sum = history[0]['sum']
    nums1 = pick_two_nums(final_dual[0], latest_sum)
    nums2 = pick_two_nums(final_dual[1], latest_sum) if len(final_dual) > 1 else []
    last_was_reverse = is_reverse
    return {
        'env': {'strong': '强势期', 'switching': '切换期', 'declining': '衰退期', 'chaos': '混乱期'}[env],
        'signal': get_signal_level(env, max_count),
        'action': '🚀 极佳周期：重点出击！' if env == 'strong' else ('🔄 衰退/混乱期：开启反冲模式(反买)！' if is_reverse else '⚠️ 切换期：建议观望'),
        'h10': f"{h10*100:.1f}%", 'h30': f"{h30*100:.1f}%", 'h50': f"{h50*100:.1f}%",
        'latest': history[0], 'normal_remain': normal_remain, 'remain_dual': final_dual,
        'is_reverse': is_reverse, 'nums1': nums1, 'nums2': nums2
    }

# ================= 机器人 UI 格式化 =================
def get_start_keyboard():
    keyboard = [
        [InlineKeyboardButton("🔄 立即预测", callback_data='btn_yuce'), InlineKeyboardButton("📊 算法状态", callback_data='btn_algo')],
        [InlineKeyboardButton("🔔 播报开关", callback_data='btn_bobo'), InlineKeyboardButton("📖 指令表", callback_data='btn_help')]
    ]
    return InlineKeyboardMarkup(keyboard)

def format_prediction_msg(res):
    if not res: return "获取数据失败，请稍后再试。"
    latest = res['latest']
    msg = f"🎰 **恋情预测**\n"
    msg += f"━━━━━━━━━━━━━━━\n"
    msg += f"📅 **期号**：`{latest['expect']}`\n"
    msg += f"🎲 **上期**：{latest['sum']} · {latest['type']}\n"
    msg += f"📊 **环境**：{res['env']} | **信号**：{res['signal']}\n"
    msg += f"🎯 **建议**：{res['action']}\n"
    msg += f"━━━━━━━━━━━━━━━\n"
    if res['is_reverse']:
        msg += f"📉 原算法：~~{res['normal_remain'][0]}~~ 与 ~~{res['normal_remain'][1]}~~\n"
        msg += f"🚨 **触发反冲策略！(反买)**\n"
        if REVERSE_BUY_BOTH:
            msg += f"👉 【 **{res['remain_dual'][0]}** 】 特码: `{res['nums1'][0]}` `{res['nums1'][1]}`\n"
            msg += f"👉 【 **{res['remain_dual'][1]}** 】 特码: `{res['nums2'][0]}` `{res['nums2'][1]}`\n"
        else:
            msg += f"👉 【 **{res['remain_dual'][0]}** 】 特码: `{res['nums1'][0]}` `{res['nums1'][1]}`\n"
    else:
        msg += f"🎲 **下期推荐**：\n"
        msg += f"👉 【 **{res['remain_dual'][0]}** 】 特码: `{res['nums1'][0]}` `{res['nums1'][1]}`\n"
        msg += f"👉 【 **{res['remain_dual'][1]}** 】 特码: `{res['nums2'][0]}` `{res['nums2'][1]}`\n"
    msg += f"━━━━━━━━━━━━━━━\n"
    msg += f"📈 **参考命中率**：近10: {res['h10']} | 近30: {res['h30']} | 近50: {res['h50']}\n"
    msg += f"📊 **累计战绩**：正常期 {stat_hit}/{stat_total} | 反冲期 {rev_hit}/{rev_total}\n"
    return msg

# ================= 指令与事件处理 =================
async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_chat.id
    user_name = update.effective_user.first_name or "朋友"
    is_act = check_user_auth(user_id)
    remain = get_remain_time(user_id)
    if is_act: status_str = f"🟢 已授权 (剩余 {remain})"
    else: status_str = "🔴 未授权 · 请联系管理员 @Lqlove2"
    text = (f"👋 你好，{user_name}\n欢迎使用 **恋情预测**\n\n状态：{status_str}\n私信播报：开\n━━━━━━━━━━━━━━\n每期开奖后自动推送下一期预测\n随时发 /yuce 立刻取本期")
    await update.message.reply_text(text, parse_mode='Markdown', reply_markup=get_start_keyboard())

async def yuce_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_chat.id
    if not check_user_auth(user_id):
        await update.message.reply_text("🔴 你还没有使用资格或已过期。\n请联系管理员 @Lqlove2 开通权限。", parse_mode='Markdown')
        return
    msg = await update.message.reply_text("⏳ 正在拉取数据并进行深度计算...")
    history = fetch_history()
    if history:
        res = process_prediction(history)
        await msg.edit_text(format_prediction_msg(res), parse_mode='Markdown')
    else:
        await msg.edit_text("❌ 获取开奖数据失败，请稍后重试。")

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = ("📖 **指令表**\n\n🎯 立即获取本期预测  /yuce\n📊 算法回测状态  /algo\n👤 我的状态  /me\n📖 指令表  /help")
    await update.message.reply_text(text, parse_mode='Markdown')

async def me_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_chat.id
    user_name = update.effective_user.first_name or "朋友"
    is_act = check_user_auth(user_id)
    if is_act: status_str = f"🟢 已授权\n剩余时间：{get_remain_time(user_id)}"
    else: status_str = "🔴 未授权或已过期\n请联系管理员 @Lqlove2"
    text = f"👤 **个人信息**\n\n名字：{user_name}\nID：`{user_id}`\n状态：{status_str}"
    await update.message.reply_text(text, parse_mode='Markdown')

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.message.chat.id
    if query.data == 'btn_yuce':
        if not check_user_auth(user_id):
            await query.message.reply_text("🔴 你还没有使用资格或已过期。\n请联系管理员 @Lqlove2", parse_mode='Markdown')
            return
        history = fetch_history()
        if history:
            res = process_prediction(history)
            await query.message.reply_text(format_prediction_msg(res), parse_mode='Markdown')
    elif query.data == 'btn_algo':
        text = (f"📊 **算法回测状态**\n━━━━━━━━━━━━\n近10期命中: {latest_result['h10'] if latest_result else '--'}\n近30期命中: {latest_result['h30'] if latest_result else '--'}\n近50期命中: {latest_result['h50'] if latest_result else '--'}\n")
        await query.message.reply_text(text, parse_mode='Markdown')
    elif query.data == 'btn_bobo':
        await query.message.reply_text("🔔 播报状态已切换！(当前默认全开)")
    elif query.data == 'btn_help':
        context.args = []
        await help_cmd(query.message, context)

# ================= 自动后台播报系统 =================
is_running = True
async def monitor_task(app: Application):
    global latest_result, is_running
    last_period = None
    await asyncio.sleep(2)
    while is_running:
        try:
            history = fetch_history()
            if history:
                new_period = int(history[0]['expect'])
                if new_period != last_period:
                    last_period = new_period
                    res = process_prediction(history)
                    latest_result = res
                    if res:
                        for uid in AUTH_USERS.keys():
                            if check_user_auth(uid):
                                try:
                                    await app.bot.send_message(chat_id=uid, text="🔔 **新一期开奖播报**\n\n" + format_prediction_msg(res), parse_mode='Markdown')
                                    await asyncio.sleep(0.5)
                                except Exception as e: print(f"推送给 {uid} 失败: {e}")
        except Exception as e: print("后台监控网络波动:", e)
        for _ in range(20):
            if not is_running: break
            await asyncio.sleep(1)

async def post_init(app: Application):
    commands = [BotCommand("start", "启动/面板"), BotCommand("yuce", "立即预测"), BotCommand("me", "我的状态"), BotCommand("help", "指令表")]
    await app.bot.set_my_commands(commands)
    asyncio.create_task(monitor_task(app))

# ================= 🕸️ 防休眠 Web 服务 =================
app_web = Flask(__name__)
@app_web.route('/')
def health_check():
    return "Bot is running 24/7!"

def run_web():
    app_web.run(host='0.0.0.0', port=8080)

def main():
    threading.Thread(target=run_web, daemon=True).start()
    app = Application.builder().token(TELEGRAM_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("yuce", yuce_cmd))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("me", me_cmd))
    app.add_handler(CallbackQueryHandler(button_handler))
    
    print("机器人及 Web 服务已启动...")
    try:
        app.run_polling()
    except ValueError:
        pass

if __name__ == '__main__':
    main()