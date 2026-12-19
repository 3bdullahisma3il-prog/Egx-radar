import time
import urllib.parse
import feedparser
import pandas as pd
import streamlit as st
from tradingview_ta import TA_Handler, Interval
from google import genai

# 1. إعدادات الصفحة والواجهة
st.set_page_config(page_title="رادار البورصة المصرية الذكي", layout="wide")
st.title("📡 رادار البورصة المصرية (تحليل الشاشة + الأخبار والسياسة)")

# القائمة الجانبية للإعدادات
with st.sidebar:
    st.header("⚙️ إعدادات الرادار")
    api_key = st.text_input(
        "مفتاح Google Gemini API",
        type="password",
        help="احصل عليه مجاناً من Google AI Studio"
    )
    ai_model = st.selectbox(
        "نموذج الذكاء الاصطناعي",
        ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.5-pro"],
        index=0
    )
    stocks_input = st.text_area(
        "رموز الأسهم (مفصولة بفاصلة)",
        "COMI, EFID, TMGH, HRHO, SWDY, FWRY"
    )
    timeframe = st.selectbox("الإطار الزمني للتحليل الفني", ["15 دقيقة", "ساعة", "يومي"])
    run_btn = st.button("🚀 تشغيل الرادار الآن", use_container_width=True)

# تحويل الإطار الزمني
interval_map = {
    "15 دقيقة": Interval.INTERVAL_15_MINUTES,
    "ساعة": Interval.INTERVAL_1_HOUR,
    "يومي": Interval.INTERVAL_1_DAY,
}

# 2. دالة سحب بيانات الشاشة من TradingView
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
                "السعر الحالي": f"{price:.2f}" if price is not None else "غير متاح",
                "حجم التداول (السيولة)": f"{int(volume):,}" if volume is not None else "-",
                "مؤشر RSI": f"{rsi:.2f}" if rsi is not None else "-",
                "إشارة الشاشة": signal,
                "التفصيل الفني": rec,
            })
        except Exception as e:
            results.append({
                "السهم": sym,
                "السعر الحالي": "غير متاح",
                "حجم التداول (السيولة)": "-",
                "مؤشر RSI": "-",
                "إشارة الشاشة": "⚠️ خطأ في الرمز",
                "التفصيل الفني": str(e),
            })

        if i < len(clean_symbols) - 1:
            time.sleep(0.4)

    return pd.DataFrame(results)

# 3. دالة جلب أحدث الأخبار السياسية والاقتصادية
def get_egypt_news():
    queries = ["البورصة المصرية", "الاقتصاد المصري البنك المركزي", "أخبار الشرق الأوسط اقتصاد"]
    seen_titles = set()
    news_items = []

    for q in queries:
        try:
            encoded_q = urllib.parse.quote(q)
            url = f"https://google.com{encoded_q}&hl=ar&gl=EG&ceid=EG:ar"
            feed = feedparser.parse(url)
            for entry in feed.entries[:4]:
                title = entry.get("title", "").strip()
                link = entry.get("link", "")
                if title and title not in seen_titles:
                    seen_titles.add(title)
                    news_items.append({"title": title, "link": link})
        except Exception:
            continue

    return news_items[:10]

# 4. دالة التحليل الذكي المدمج (Google GenAI SDK)
def analyze_with_ai(api_key, model_name, df_market, news_list):
    client = genai.Client(api_key=api_key)

    market_text = df_market.to_string(index=False) if not df_market.empty else "لا توجد بيانات سوق."
    news_text = "\n".join(f"- {n['title']}" for n in news_list) if news_list else "لم تتوفر أخبار حالياً."

    prompt = f"""
أنت محلل مالي وخبير في البورصة المصرية (EGX).
لديك البيانات اللحظية التالية لشاشة التداول:
{market_text}

ولديك أحدث عناوين الأخبار السياسية والاقتصادية الآن:
{news_text}

المطلوب منك في نقاط مختصرة وواضحة وباللغة العربية:
1. تقييم الوضع السياسي والاقتصادي العام وتأثيره على السوق اليوم (إيجابي / حذر / سلبي).
2. ترشيح أفضل سهم أو سهمين من الجدول بناءً على توافق إشارة الشاشة ومؤشر RSI والسيولة مع الأخبار (مع استبعاد أي سهم به خطأ).
3. تحذير واضح إذا كانت هناك أخبار سياسية أو اقتصادية تستدعي الحذر وعدم المخاطرة.
"""
    response = client.models.generate_content(
        model=model_name,
        contents=prompt
    )
    return response.text

# 5. عرض النتائج في الواجهة
if run_btn:
    symbols = stocks_input.split(",")

    col1, col2 = st.columns([1.3, 1])

    with col1:
        st.subheader("📊 1. رادار الشاشة والسيولة (EGX)")
        with st.spinner("جاري سحب بيانات السوق..."):
            df_stocks = get_market_data(symbols, interval_map[timeframe])
            if df_stocks.empty:
                st.warning("الرجاء إدخال رمز سهم واحد على الأقل.")
            else:
                st.dataframe(df_stocks, use_container_width=True, hide_index=True)

    with col2:
        st.subheader("📰 2. نبض الأخبار والسياسة")
        with st.spinner("جاري قراءة الأخبار..."):
            latest_news = get_egypt_news()
            if latest_news:
                for item in latest_news:
                    if item["link"]:
                        st.markdown(f"- [{item['title']}]({item['link']})")
                    else:
                        st.write(f"- {item['title']}")
            else:
                st.warning("تعذر جلب الأخبار حالياً، تأكد من الاتصال بالإنترنت.")

    st.divider()
    st.subheader("🧠 3. القرار المدمج للذكاء الاصطناعي")
    if api_key:
        with st.spinner("الذكاء الاصطناعي يربط أرقام الشاشة بالأخبار..."):
            try:
                ai_verdict = analyze_with_ai(api_key, ai_model, df_stocks, latest_news)
                st.info(ai_verdict)
                st.caption("⚠️ تنبيه: هذا التحليل استرشادي وتعليمي فقط ولا يُعد توصية مالية أو دعوة للشراء أو البيع.")
            except Exception as e:
                st.error(f"حدث خطأ في الاتصال بالذكاء الاصطناعي: {e}")
    else:
        st.warning("⚠️ أدخل مفتاح Gemini API في القائمة الجانبية لتفعيل التحليل السياسي والاقتصادي المدمج.")
else:
    st.info("👈 اضغط على زر **(تشغيل الرادار الآن)** من القائمة الجانبية لبدء الفحص.")

