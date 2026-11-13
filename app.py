import streamlit as st
from pathlib import Path

# ============================================================
# FINDIT CAMPUS - WORKING STARTER APPLICATION
# Public pages and login preview. Real authentication and
# lost/found database operations will be added in later phases.
# ============================================================

st.set_page_config(
    page_title="FindIt Campus",
    page_icon="🔎",
    layout="wide",
    initial_sidebar_state="expanded",
)

# -------------------- SESSION STATE --------------------

if "page" not in st.session_state:
    st.session_state.page = "home"

if "login_email" not in st.session_state:
    st.session_state.login_email = ""

if "login_password" not in st.session_state:
    st.session_state.login_password = ""

if "login_role" not in st.session_state:
    st.session_state.login_role = "Student"


def navigate(page_name: str):
    st.session_state.page = page_name


# -------------------- DATABASE INITIALIZATION --------------------
# The public UI can still open if database.py has a temporary issue.
# The database module is expected to provide initialize_database().

database_ready = False
database_message = ""

try:
    from database import initialize_database
    initialize_database()
    database_ready = True
except Exception as exc:
    database_message = str(exc)


# -------------------- CUSTOM STYLE --------------------

st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700;800&display=swap');

    html, body, [class*="css"] {
        font-family: 'DM Sans', sans-serif;
    }

    .stApp {
        background:
            radial-gradient(circle at 12% 8%, rgba(31, 111, 235, 0.13), transparent 28%),
            radial-gradient(circle at 90% 20%, rgba(124, 58, 237, 0.12), transparent 26%),
            #080d18;
        color: #edf2ff;
    }

    [data-testid="stHeader"] {
        background: rgba(8, 13, 24, 0.85);
    }

    [data-testid="stSidebar"] {
        background: #0d1423;
        border-right: 1px solid rgba(255,255,255,0.08);
    }

    [data-testid="stSidebar"] * {
        color: #e8eefc;
    }

    .hero {
        padding: 62px 42px;
        border: 1px solid rgba(255,255,255,0.12);
        border-radius: 24px;
        background: linear-gradient(130deg, rgba(21,42,76,0.96), rgba(28,22,58,0.96));
        box-shadow: 0 20px 70px rgba(0,0,0,0.28);
        margin: 18px 0 28px 0;
    }

    .eyebrow {
        color: #8db8ff;
        font-size: 0.78rem;
        font-weight: 800;
        letter-spacing: 0.16em;
        text-transform: uppercase;
    }

    .hero h1 {
        color: white;
        font-size: clamp(2.2rem, 5vw, 4rem);
        line-height: 1.08;
        margin: 14px 0;
        font-weight: 800;
    }

    .hero p {
        color: #c6d2e8;
        font-size: 1.08rem;
        max-width: 720px;
        line-height: 1.7;
    }

    .section-label {
        color: #8db8ff;
        font-weight: 800;
        font-size: 0.76rem;
        letter-spacing: 0.15em;
        margin-bottom: 8px;
    }

    .feature-card {
        background: rgba(17, 27, 45, 0.92);
        border: 1px solid rgba(255,255,255,0.10);
        border-radius: 16px;
        padding: 22px;
        min-height: 165px;
        margin-bottom: 14px;
    }

    .feature-card h3 {
        color: #ffffff;
        margin: 0 0 8px 0;
        font-size: 1.08rem;
    }

    .feature-card p {
        color: #aebbd1;
        line-height: 1.55;
        margin: 0;
    }

    .muted {
        color: #aebbd1;
    }

    .footer {
        border-top: 1px solid rgba(255,255,255,0.10);
        margin-top: 55px;
        padding: 24px 8px 12px 8px;
        text-align: center;
        color: #8795ad;
        font-size: 0.88rem;
    }

    div.stButton > button {
        border-radius: 10px;
        min-height: 42px;
        font-weight: 700;
    }

    div[data-testid="stMetric"] {
        background: rgba(17, 27, 45, 0.85);
        border: 1px solid rgba(255,255,255,0.09);
        padding: 16px;
        border-radius: 14px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


# -------------------- SIDEBAR NAVIGATION --------------------

with st.sidebar:
    st.markdown("## 🔎 FindIt Campus")
    st.caption("Your Campus. One Community.")
    st.divider()

    if st.button("🏠  Home", use_container_width=True):
        navigate("home")

    if st.button("✨  Features", use_container_width=True):
        navigate("features")

    if st.button("🧭  How It Works", use_container_width=True):
        navigate("how")

    if st.button("ℹ️  About", use_container_width=True):
        navigate("about")

    st.divider()

    if st.button("🔐  Login", use_container_width=True, type="primary"):
        navigate("login")

    st.divider()
    st.caption("Academic Project · 2026–27")


# -------------------- HOME PAGE --------------------

if st.session_state.page == "home":

    st.markdown(
        """
        <div class="hero">
            <div class="eyebrow">CAMPUS COMMUNITY PLATFORM</div>
            <h1>Lost something?<br>Find it on campus.</h1>
            <p>
                A central place for students and faculty to report lost items,
                share found items, discover campus updates and connect with
                their college community.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    col_a, col_b = st.columns([1, 1])

    with col_a:
        if st.button("Explore FindIt Campus →", type="primary", use_container_width=True):
            navigate("features")

    with col_b:
        if st.button("Sign in to continue", use_container_width=True):
            navigate("login")

    st.write("")
    st.markdown("### One campus. Multiple ways to connect.")
    cards = st.columns(3)

    card_data = [
        ("🔎", "Lost & Found", "Report missing belongings and discover found items."),
        ("👥", "Student Community", "Share campus announcements and useful updates."),
        ("🤖", "AI-assisted Matching", "Find potentially related lost and found reports."),
    ]

    for column, (icon, title, description) in zip(cards, card_data):
        with column:
            st.markdown(
                f"""
                <div class="feature-card">
                    <div style="font-size:1.8rem;margin-bottom:12px;">{icon}</div>
                    <h3>{title}</h3>
                    <p>{description}</p>
                </div>
                """,
                unsafe_allow_html=True,
            )

    st.info(
        "AI suggestions are intended to help users discover possible matches. "
        "They do not prove ownership or guarantee that two reports refer to the same item."
    )


# -------------------- FEATURES PAGE --------------------

elif st.session_state.page == "features":

    st.markdown('<div class="section-label">WHAT YOU CAN DO</div>', unsafe_allow_html=True)
    st.title("FindIt Campus Features")
    st.write("A campus-focused platform combining lost-and-found services with community information.")

    feature_sections = [
        (
            "1. Lost and Found",
            "Students can submit lost and found reports with item names, "
            "descriptions, photographs, categories, colours and campus locations.",
        ),
        (
            "2. Student Community",
            "Students and authorized faculty can share community information, "
            "announcements and career development opportunities.",
        ),
        (
            "3. AI-assisted Matching",
            "Text similarity can compare lost and found descriptions and suggest "
            "potentially related reports for users to review.",
        ),
        (
            "4. Administration",
            "Administrators can manage accounts, review content, handle reports "
            "and monitor platform activity.",
        ),
    ]

    for title, description in feature_sections:
        with st.container(border=True):
            st.subheader(title)
            st.write(description)

    if st.button("Go to Login →", type="primary"):
        navigate("login")


# -------------------- HOW IT WORKS PAGE --------------------

elif st.session_state.page == "how":

    st.markdown('<div class="section-label">SIMPLE PROCESS</div>', unsafe_allow_html=True)
    st.title("How FindIt Campus Works")

    steps = [
        ("01", "Access the platform", "Open FindIt Campus and explore the public platform."),
        ("02", "Create an account", "Register using the campus registration process when enabled."),
        ("03", "Share information", "Publish community posts or lost-and-found reports."),
        ("04", "Discover matches", "Search reports and review AI-assisted suggestions."),
        ("05", "Connect and recover", "Contact the relevant user and complete ownership verification."),
    ]

    for number, title, description in steps:
        with st.container(border=True):
            st.markdown(f"### {number} — {title}")
            st.write(description)


# -------------------- ABOUT PAGE --------------------

elif st.session_state.page == "about":

    st.markdown('<div class="section-label">PROJECT INFORMATION</div>', unsafe_allow_html=True)
    st.title("About FindIt Campus")

    st.write(
        "FindIt Campus is an academic project focused on building an intelligent "
        "campus lost-and-found and student community platform."
    )

    st.write("**Project domain:** Data Science, Natural Language Processing and Web Development.")
    st.write("**Technology stack:** Python, Streamlit, SQLite, Pandas, Scikit-learn and Plotly.")

    st.info("Developed as an academic project for the 2026–27 academic year.")

    if database_ready:
        st.success("Database initialization completed.")
    else:
        st.warning(
            "The public interface is running, but database initialization needs attention. "
            "Check database.py. Details: " + database_message
        )


# -------------------- LOGIN PAGE (PREVIEW ONLY) --------------------

elif st.session_state.page == "login":

    st.markdown('<div class="section-label">WELCOME BACK</div>', unsafe_allow_html=True)
    st.title("Sign in to FindIt Campus")
    st.write("Access your campus community, opportunities and lost-and-found services.")

    left, center, right = st.columns([1, 1.5, 1])

    with center:
        with st.container(border=True):
            st.subheader("Account Login")

            email = st.text_input(
                "Email Address",
                placeholder="Enter your college email",
                key="login_email",
            )

            password = st.text_input(
                "Password",
                type="password",
                placeholder="Enter your password",
                key="login_password",
            )

            role = st.selectbox(
                "Account Type",
                ["Student", "Faculty", "Administrator"],
                key="login_role",
            )

            if st.button("Sign In", use_container_width=True, type="primary"):
                if not email.strip() or not password:
                    st.error("Please enter your email and password.")
                else:
                    st.warning(
                        "This is a UI preview. Credentials are not being verified yet. "
                        "Real registration and secure authentication must be implemented before deployment."
                    )

            st.divider()
            st.write("New to FindIt Campus?")
            st.caption("Registration will be implemented in the authentication phase.")
            st.caption("Selected account type: " + role)


# -------------------- FOOTER --------------------

st.markdown(
    """
    <div class="footer">
        <b>🔎 FindIt Campus</b><br><br>
        Your Campus. One Community.<br>
        Academic Project 2026–27<br><br>
        © FindIt Campus. All rights reserved.
    </div>
    """,
    unsafe_allow_html=True,
)
