import time
import urllib.parse
import requests
import feedparser
import pandas as pd
import streamlit as st
from tradingview_ta import TA_Handler, Interval
from google import genai
from google.genai import types

# 1. إعدادات الصفحة
st.set_page_config(
    page_title="ماسح البورصة المصرية الشامل (Top 10)",
    layout="wide",
    initial_sidebar_state="expanded"
)
st.title("🦅 ماسح البورصة المصرية الشامل (أفضل 10 وأسوأ 10 + رؤية السوق)")

# قائمة بأهم 50 سهماً نشطاً في البورصة المصرية (EGX30 + EGX70)
DEFAULT_EGX_STOCKS = (
    "COMI, TMGH, HRHO, SWDY, FWRY, EFID, ESRS, ABUK, MFPC, SKPC, "
    "ETEL, ORWE, EAST, PHDC, OCDI, MNHD, HELI, EMFD, MASR, EFIH, "
    "CIEB, ADIB, FAIT, HDBK, EXPA, CANA, EKHO, EKHOA, JUFO, DOMT, "
    "CLHO, ISPH, RMDA, PHAR, AUTO, GBCO, MTIE, BTFH, CIRA, AMOC, "
    "ALCN, CSAG, ETRS, CCAP, OIH, ACAMD, ASCM, EGAL, KIMA, ZMID"
)

with st.sidebar:
    st.header("⚙️ 1. الذكاء الاصطناعي")
    api_key = st.text_input("مفتاح Google Gemini API", type="password")
    ai_model = st.selectbox(
        "النموذج",
        ["gemini-3.5-flash-lite", "gemini-4-hydrogen", "gemini-3.8-flash"],
        index=0
    )

    st.header("📲 2. تليجرام")
    tg_token = st.text_input("Telegram Bot Token", type="password")
    tg_chat_id = st.text_input("رابط القناة أو Chat ID", value="2136967025")

    st.header("🔍 3. نطاق المسح الشامل")
    stocks_input = st.text_area("قائمة أسهم الفحص (50 سهم)", DEFAULT_EGX_STOCKS, height=130)
    timeframe = st.selectbox("الإطار الزمني للفرز", ["يومي", "ساعة", "15 دقيقة"], index=0)
    auto_loop = st.checkbox("🔄 مسح تلقائي كل 30 دقيقة")
    run_btn = st.button("🚀 ابدأ المسح الشامل الآن", use_container_width=True)

interval_map = {
    "يومي": Interval.INTERVAL_1_DAY,
    "ساعة": Interval.INTERVAL_1_HOUR,
    "15 دقيقة": Interval.INTERVAL_15_MINUTES,
}

# إرسال رسالة لتليجرام
def send_telegram(token, chat_id, message):
    token, chat_id = token.strip(), chat_id.strip()
    if not token or not chat_id:
        return False, "بيانات تليجرام ناقصة"
    try:
        base_tg = "".join(["https://", "api.telegram.org", "/bot"])
        url = f"{base_tg}{token}/sendMessage"
        for i in range(0, len(message), 4000):
            res = requests.post(url, json={"chat_id": chat_id, "text": message[i:i+4000]}, timeout=15)
            if res.status_code != 200:
                return False, res.text
        return True, "تم الإرسال"
    except Exception as e:
        return False, str(e)

# دالة تقييم وفرز كل الأسهم
def scan_all_stocks(symbols_list, selected_interval):
    results = []
    clean_symbols = list(dict.fromkeys(s.strip().upper() for s in symbols_list if s.strip()))
    progress_bar = st.progress(0, text="جاري فحص أسهم السوق...")

    for i, sym in enumerate(clean_symbols):
        try:
            handler = TA_Handler(
                symbol=sym,
                screener="egypt",
                exchange="EGX",
                interval=selected_interval
            )
            analysis = handler.get_analysis()
            rec = analysis.summary.get("RECOMMENDATION", "NEUTRAL")
            ind = analysis.indicators or {}

            price = ind.get("close", 0)
            change = ind.get("change", 0)
            volume = ind.get("volume", 0)
            rsi = ind.get("RSI", 50)
            ema20 = ind.get("EMA20", 0)
            ema50 = ind.get("EMA50", 0)
            macd = ind.get("MACD.macd", 0)
            macd_sig = ind.get("MACD.signal", 0)

            # حساب نقاط القوة الرقمية للسهم (Score)
            score = 50
            if rec == "STRONG_BUY":
                score += 25
            elif rec == "BUY":
                score += 12
            elif rec == "SELL":
                score -= 12
            elif rec == "STRONG_SELL":
                score -= 25

            if price > ema20 and ema20 > ema50:
                score += 15
            elif price < ema20 and ema20 < ema50:
                score -= 15

            if macd > macd_sig:
                score += 10
            else:
                score -= 10

            # تعديل طفيف بناءً على الزخم اليومي والسيولة
            score += max(min(change * 1.5, 10), -10)
            if rsi > 75:
                score -= 8  # خصم بسيط للتضخم الشديد

            score = round(max(min(score, 100), 0), 1)

            if score >= 75:
                status = "🟢 ممتاز (شراء)"
            elif score >= 60:
                status = "🔵 إيجابي"
            elif score <= 30:
                status = "🔴 ضعيف جداً (بيع)"
            elif score <= 42:
                status = "🟠 سلبي"
            else:
                status = "⚪ محايد"

            results.append({
                "السهم": sym,
                "التقييم": score,
                "السعر": round(price, 2),
                "التغير%": round(change, 2),
                "السيولة": int(volume),
                "RSI": round(rsi, 1),
                "الحالة": status,
            })
        except Exception:
            pass

        progress_bar.progress((i + 1) / len(clean_symbols), text=f"تم فحص {i + 1} من {len(clean_symbols)} سهم ({sym})...")
        time.sleep(0.35)

    progress_bar.empty()
    return pd.DataFrame(results)

# جلب الأخبار
def get_egypt_news():
    queries = ["البورصة المصرية EGX", "البنك المركزي المصري الاقتصاد", "أخبار الشرق الأوسط اقتصاد"]
    seen, items = set(), []
    base_news = "".join(["https://", "google.com", "/rss/search?q="])
    for q in queries:
        try:
            url = f"{base_news}{urllib.parse.quote(q)}&hl=ar&gl=EG&ceid=EG:ar"
            res = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
            feed = feedparser.parse(res.content)
            for entry in feed.entries[:4]:
                t = entry.get("title", "").strip()
                if t and t not in seen:
                    seen.add(t)
                    items.append({"title": t, "link": entry.get("link", "")})
        except Exception:
            continue
    return items[:10]

# توليد رؤية السوق والتقرير الشامل
def generate_market_report(api_key, model_name, df_top10, df_bottom10, market_stats, news_list):
    client = genai.Client(api_key=api_key.strip())
    top_txt = df_top10.to_string(index=False)
    bot_txt = df_bottom10.to_string(index=False)
    news_txt = "\n".join(f"- {n['title']}" for n in news_list) if news_list else "لا توجد أخبار جديدة."

    prompt = f"""
أنت كبير استراتيجيي الأسواق في البورصة المصرية (EGX).
إحصائية المسح الشامل للسوق الآن:
- إجمالي الأسهم المفحوصة: {market_stats['total']}
- أسهم إيجابية (تقييم >= 60): {market_stats['bullish']}
- أسهم سلبية (تقييم <= 42): {market_stats['bearish']}
- أسهم محايدة: {market_stats['neutral']}

🏆 أفضل 10 أسهم (الأقوى فنياً وسيولة):
{top_txt}

📉 أسوأ 10 أسهم (الأضعف فنياً):
{bot_txt}

📰 أحدث الأخبار السياسية والاقتصادية:
{news_txt}

اكتب تقريراً احترافياً ومنظماً بالعربية (مناسب للنشر في قناة تليجرام) يشمل:
1. **رؤية السوق العامة:** هل السوق في اتجاه تجميع وشراء أم تصريف وحذر؟ ولماذا؟
2. **أبرز 3 فرص من قائمة أفضل 10:** مع ذكر السعر والتقييم والسيولة.
3. **أسهم يجب الحذر منها من قائمة أسوأ 10:** لتجنب الخسارة أو جني الأرباح.
4. **الخلاصة السياسية والاقتصادية:** تأثير الأخبار الحالية على جلسة التداول.
"""
    response = client.models.generate_content(
        model=model_name,
        contents=prompt,
        config=types.GenerateContentConfig(temperature=0.1)
    )
    return response.text

def run_full_scan():
    symbols = stocks_input.split(",")
    df_all = scan_all_stocks(symbols, interval_map[timeframe])

    if df_all.empty:
        st.error("تعذر سحب البيانات حالياً (قد يكون هناك ضغط مؤقت على المصدر، حاول بعد دقيقة).")
        return

    # ترتيب الأسهم لاستخراج أفضل 10 وأسوأ 10
    df_sorted = df_all.sort_values(by=["التقييم", "السيولة"], ascending=[False, False])
    df_top10 = df_sorted.head(10).copy()
    df_bottom10 = df_sorted.tail(10).sort_values(by="التقييم", ascending=True).copy()

    # إحصائيات اتساع السوق (Market Breadth)
    stats = {
        "total": len(df_all),
        "bullish": int((df_all["التقييم"] >= 60).sum()),
        "bearish": int((df_all["التقييم"] <= 42).sum()),
        "neutral": int(((df_all["التقييم"] > 42) & (df_all["التقييم"] < 60)).sum()),
    }

    # عرض ملخص سريع بالأرقام
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("الأسهم المفحوصة", stats["total"])
    m2.metric("أسهم إيجابية 🟢", stats["bullish"])
    m3.metric("أسهم محايدة ⚪", stats["neutral"])
    m4.metric("أسهم سلبية 🔴", stats["bearish"])

    st.divider()
    col1, col2 = st.columns(2)
    with col1:
        st.subheader("🏆 أفضل 10 أسهم في السوق")
        st.dataframe(df_top10, use_container_width=True, hide_index=True)

    with col2:
        st.subheader("📉 أسوأ 10 أسهم في السوق")
        st.dataframe(df_bottom10, use_container_width=True, hide_index=True)

    st.divider()
    st.subheader("🧠 رؤية السوق والتقرير الاستراتيجي")
    latest_news = get_egypt_news()
    ai_report = ""

    if api_key:
        with st.spinner("الذكاء الاصطناعي يصيغ رؤية السوق الشاملة..."):
            try:
                ai_report = generate_market_report(api_key, ai_model, df_top10, df_bottom10, stats, latest_news)
                st.info(ai_report)
            except Exception as e:
                st.error(f"خطأ في الذكاء الاصطناعي: {e}")
    else:
        st.warning("⚠️ أدخل مفتاح Gemini API لتوليد رؤية السوق والتقرير الاستراتيجي.")

    # إرسال التقرير لقناة تليجرام
    if tg_token and tg_chat_id:
        top_list_str = "\n".join(
            f"{idx+1}. {r['السهم']} ({r['السعر']} ج | {r['التغير%']}%) — تقييم: {r['التقييم']}/100"
            for idx, (_, r) in enumerate(df_top10.iterrows())
        )
        bot_list_str = "\n".join(
            f"{idx+1}. {r['السهم']} ({r['السعر']} ج | {r['التغير%']}%) — تقييم: {r['التقييم']}/100"
            for idx, (_, r) in enumerate(df_bottom10.iterrows())
        )

        tg_msg = (
            f"🦅 التقرير الشامل للبورصة المصرية ({timeframe})\n"
            f"📊 حالة السوق: {stats['bullish']} إيجابي | {stats['neutral']} محايد | {stats['bearish']} سلبي\n\n"
            f"🏆 أفضل 10 أسهم:\n{top_list_str}\n\n"
            f"📉 أسوأ 10 أسهم:\n{bot_list_str}\n"
        )
        if ai_report:
            tg_msg += f"\n🧠 رؤية السوق الاستراتيجية:\n{ai_report}\n"
        tg_msg += "\n⚠️ تنبيه: تحليل آلي استرشادي وليس توصية مالية."

        ok, status = send_telegram(tg_token, tg_chat_id, tg_msg)
        if ok:
            st.success(f"✅ تم نشر التقرير الشامل في ({tg_chat_id})!")
        else:
            st.error(f"❌ فشل النشر على تليجرام: {status}")

if run_btn or auto_loop:
    run_full_scan()
    if auto_loop:
        st.caption("⏳ في وضع المسح الدوري... سيعيد الفحص بعد 30 دقيقة.")
        time.sleep(1800)
        st.rerun()
else:
    st.info("👈 اضغط على **(ابدأ المسح الشامل الآن)** لفحص 50 سهماً واستخراج أفضل 10 وأسوأ 10 مع رؤية السوق.")
