import time
import urllib.parse
import requests
import feedparser
import pandas as pd
import streamlit as st
from tradingview_ta import TA_Handler, Interval
from google import genai

# 1. إعدادات الصفحة والواجهة
st.set_page_config(
    page_title="رادار البورصة المصرية الذكي",
    layout="wide",
    initial_sidebar_state="expanded"
)
st.title("📡 رادار البورصة المصرية + تنبيهات تليجرام")

# القائمة الجانبية للإعدادات
with st.sidebar:
    st.header("⚙️ 1. إعدادات الذكاء الاصطناعي")
    api_key = st.text_input("مفتاح Google Gemini API", type="password")
    ai_model = st.selectbox(
        "نموذج الذكاء الاصطناعي",
        ["gemini-3.5-flash-lite", "gemini-4-hydrogen", "gemini-3.8-flash"],
        index=0
    )

    st.header("📲 2. إعدادات تليجرام")
    tg_token = st.text_input("Telegram Bot Token", type="password")
    tg_chat_id = st.text_input("Telegram Chat ID", value="2136967025")

    st.header("📈 3. إعدادات السوق")
    stocks_input = st.text_area(
        "رموز الأسهم (مفصولة بفاصلة)",
        "COMI, EFID, TMGH, HRHO, SWDY, FWRY"
    )
    timeframe = st.selectbox("الإطار الزمني", ["15 دقيقة", "ساعة", "يومي"])
    auto_loop = st.checkbox("🔄 تشغيل الرادار تلقائياً كل 10 دقائق")
    run_btn = st.button("🚀 فحص وإرسال لتليجرام الآن", use_container_width=True)

interval_map = {
    "15 دقيقة": Interval.INTERVAL_15_MINUTES,
    "ساعة": Interval.INTERVAL_1_HOUR,
    "يومي": Interval.INTERVAL_1_DAY,
}

# دالة إرسال رسالة على تليجرام
def send_telegram(token, chat_id, message):
    token = token.strip()
    chat_id = chat_id.strip()
    if not token or not chat_id:
        return False, "بيانات تليجرام ناقصة"
    try:
        base_tg = "".join(["https://", "api.telegram.org", "/bot"])
        url = f"{base_tg}{token}/sendMessage"
        for i in range(0, len(message), 4000):
            payload = {"chat_id": chat_id, "text": message[i:i+4000]}
            res = requests.post(url, json=payload, timeout=15)
            if res.status_code != 200:
                return False, res.text
        return True, "تم الإرسال"
    except Exception as e:
        return False, str(e)

# دالة احتياطية لسحب السعر والسيولة من Yahoo Finance عند ضغط TradingView
def get_yahoo_backup(sym):
    try:
        url = f"https://yahoo.com{sym}.CA?interval=1d&range=5d"
        headers = {"User-Agent": "Mozilla/5.0"}
        r = requests.get(url, headers=headers, timeout=10).json()
        meta = r["chart"]["result"][0]["meta"]
        price = meta.get("regularMarketPrice")
        vol = meta.get("regularMarketVolume")
        return price, vol
    except Exception:
        return None, None

# دالة سحب بيانات الشاشة مع البديل الاحتياطي
def get_market_data(symbols_list, selected_interval):
    results = []
    clean_symbols = list(dict.fromkeys(s.strip().upper() for s in symbols_list if s.strip()))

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
            indicators = analysis.indicators or {}

            price = indicators.get("close")
            volume = indicators.get("volume")
            rsi = indicators.get("RSI")

            signal = "🟢 شراء" if "BUY" in rec else ("🔴 بيع" if "SELL" in rec else "🟡 حياد")

            results.append({
                "السهم": sym,
                "السعر": f"{price:.2f}" if price is not None else "غير متاح",
                "السيولة": f"{int(volume):,}" if volume is not None else "-",
                "RSI": f"{rsi:.2f}" if rsi is not None else "-",
                "الإشارة": signal,
                "المصدر": "TradingView",
            })
        except Exception:
            # التحويل التلقائي للمصدر الاحتياطي بدون خطأ
            y_price, y_vol = get_yahoo_backup(sym)
            if y_price is not None:
                results.append({
                    "السهم": sym,
                    "السعر": f"{y_price:.2f}",
                    "السيولة": f"{int(y_vol):,}" if y_vol else "-",
                    "RSI": "-",
                    "الإشارة": "🟡 متابعة",
                    "المصدر": "Yahoo Backup",
                })
            else:
                results.append({
                    "السهم": sym,
                    "السعر": "غير متاح",
                    "السيولة": "-",
                    "RSI": "-",
                    "الإشارة": "⚠️ خطأ",
                    "المصدر": "تعذر السحب",
                })

        if i < len(clean_symbols) - 1:
            time.sleep(1.2)

    return pd.DataFrame(results)

# دالة جلب أحدث الأخبار السياسية والاقتصادية
def get_egypt_news():
    queries = ["البورصة المصرية", "الاقتصاد المصري البنك المركزي", "أخبار الشرق الأوسط اقتصاد"]
    seen_titles = set()
    news_items = []
    base_news = "".join(["https://", "google.com", "/rss/search?q="])

    for q in queries:
        try:
            encoded_q = urllib.parse.quote(q)
            url = f"{base_news}{encoded_q}&hl=ar&gl=EG&ceid=EG:ar"
            res = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
            feed = feedparser.parse(res.content)
            for entry in feed.entries[:4]:
                title = entry.get("title", "").strip()
                link = entry.get("link", "")
                if title and title not in seen_titles:
                    seen_titles.add(title)
                    news_items.append({"title": title, "link": link})
        except Exception:
            continue

    return news_items[:10]

# دالة التحليل الذكي المدمج
def analyze_with_ai(api_key, model_name, df_market, news_list):
    client = genai.Client(api_key=api_key.strip())
    market_text = df_market.to_string(index=False) if not df_market.empty else "لا توجد بيانات سوق."
    news_text = "\n".join(f"- {n['title']}" for n in news_list) if news_list else "لم تتوفر أخبار حالياً."

    prompt = f"""
أنت محلل مالي وخبير في البورصة المصرية (EGX).
بيانات الشاشة الآن:
{market_text}

أحدث الأخبار السياسية والاقتصادية:
{news_text}

اكتب تقريراً مختصراً جداً ومباشراً بالعربية (مناسب لرسالة تليجرام) يتضمن:
1. حالة السوق والسياسة اليوم (إيجابي / حذر / سلبي).
2. أفضل سهم للشراء أو البيع الآن بناءً على الشاشة والأخبار.
3. أي تحذير سياسي أو اقتصادي عاجل.
"""
    response = client.models.generate_content(
        model=model_name,
        contents=prompt
    )
    return response.text

# تنفيذ الفحص
def run_radar():
    symbols = stocks_input.split(",")
    col1, col2 = st.columns([1.3, 1])

    with col1:
        st.subheader("📊 1. رادار الشاشة والسيولة (EGX)")
        with st.spinner("جاري سحب بيانات السوق..."):
            df_stocks = get_market_data(symbols, interval_map[timeframe])
            st.dataframe(df_stocks, use_container_width=True, hide_index=True)

    with col2:
        st.subheader("📰 2. نبض الأخبار والسياسة")
        with st.spinner("جاري قراءة الأخبار..."):
            latest_news = get_egypt_news()
            if latest_news:
                for item in latest_news:
                    st.markdown(f"- [{item['title']}]({item['link']})")
            else:
                st.warning("تعذر جلب الأخبار حالياً.")

    st.divider()
    st.subheader("🧠 3. القرار المدمج للذكاء الاصطناعي")

    ai_verdict = ""
    if api_key:
        with st.spinner("الذكاء الاصطناعي يربط أرقام الشاشة بالأخبار..."):
            try:
                ai_verdict = analyze_with_ai(api_key, ai_model, df_stocks, latest_news)
                st.info(ai_verdict)
            except Exception as e:
                st.error(f"خطأ في الذكاء الاصطناعي: {e}")
    else:
        st.warning("⚠️ أدخل مفتاح Gemini API في القائمة الجانبية لتفعيل التحليل.")

    # إرسال التقرير إلى تليجرام
    if tg_token and tg_chat_id:
        summary_lines = [f"📡 تقرير رادار البورصة المصرية ({timeframe})\n"]
        for _, row in df_stocks.iterrows():
            summary_lines.append(f"• {row['السهم']}: {row['السعر']} ج | {row['الإشارة']} (RSI: {row['RSI']})")
        if ai_verdict:
            summary_lines.append(f"\n🧠 تحليل الذكاء الاصطناعي:\n{ai_verdict}")
        summary_lines.append("\n⚠️ تنبيه: تحليل استرشادي فقط وليس توصية مالية.")

        ok, status = send_telegram(tg_token, tg_chat_id, "\n".join(summary_lines))
        if ok:
            st.success("✅ تم إرسال التقرير إلى حسابك على تليجرام!")
        else:
            st.error(f"❌ فشل الإرسال لتليجرام: {status}")

if run_btn or auto_loop:
    run_radar()
    if auto_loop:
        st.caption("⏳ الرادار في وضع المراقبة التلقائية... سيعيد الفحص والإرسال بعد 10 دقائق.")
        time.sleep(600)
        st.rerun()
else:
    st.info("👈 افتح القائمة الجانبية، ضع مفتاح Gemini وبيانات تليجرام ثم اضغط **(فحص وإرسال لتليجرام الآن)**.")
