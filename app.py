from datetime import date
import html
from pathlib import Path
import pandas as pd
import plotly.express as px
import streamlit as st

from auth import authenticate_user, register_user
from database import (
    add_comment,
    create_claim,
    create_item_report,
    create_post,
    get_database_stats,
    initialize_database,
    list_admin_logs,
    list_claims,
    list_comments,
    list_item_reports,
    list_match_results,
    list_notifications,
    list_posts,
    list_users,
    mark_notifications_read,
    review_claim,
    toggle_like,
    update_item_report_status,
    update_match_status,
    update_post_status,
    update_user_status,
    get_community_profile, update_community_profile, list_community_members,
    request_follow, respond_follow_request, list_follow_requests,
    list_sent_follow_requests, cancel_follow_request, list_followers,
    list_following, unfollow_user, send_message_request, list_message_requests,
    respond_message_request, send_direct_message, list_conversations,
    list_direct_messages, can_message, list_sent_message_requests,
    get_unread_message_count, cancel_message_request,
    block_user, toggle_saved_post, list_saved_posts,
    is_post_liked, reshare_post, list_post_reshares, list_post_likes,
    create_story, list_active_stories,
    delete_post, delete_comment, delete_item_report, delete_user_account,
)
from matching import compute_matches
from storage import save_uploaded_image, save_community_video, get_media_url


def render_profile_post_interactions(post, viewer_id):
    """Show who liked a profile post and its comments/replies."""
    post_id = int(post["id"])
    likes = list_post_likes(post_id, viewer_id=viewer_id)
    with st.expander(f"♥ Likes · {len(likes)}"):
        if not likes:
            st.caption("No likes yet.")
        for person in likes:
            username = person.get("username") or "member"
            st.markdown(f"**{html.escape(str(person.get('name') or 'Campus member'))}** · @{html.escape(str(username))}")
            if person.get("department"):
                st.caption(person["department"])

    with st.expander(f"💬 Comments · {post.get('comment_count', 0)}"):
        comments = list_comments(post_id)
        top_level = [c for c in comments if not c.get("parent_comment_id")]
        replies_by_parent = {}
        for item in comments:
            if item.get("parent_comment_id"):
                replies_by_parent.setdefault(int(item["parent_comment_id"]), []).append(item)

        if not top_level:
            st.caption("No comments yet. Start the discussion.")
        for comment in top_level:
            author = html.escape(str(comment.get("author_name") or "Member"))
            body = html.escape(str(comment.get("comment_text") or ""))
            st.markdown(f"**{author}:** {body}")
            if (
                int(comment["user_id"]) == int(viewer_id)
                or int(post["user_id"]) == int(viewer_id)
            ):
                if st.button("Delete comment", key=f"profile_delete_comment_{comment['id']}"):
                    if delete_comment(comment["id"], viewer_id): st.toast("Comment deleted.")
                    st.rerun()
            for reply in replies_by_parent.get(int(comment["id"]), []):
                reply_author = html.escape(str(reply.get("author_name") or "Member"))
                reply_body = html.escape(str(reply.get("comment_text") or ""))
                st.markdown(f"&nbsp;&nbsp;↳ **{reply_author}:** {reply_body}", unsafe_allow_html=True)
                if (
                    int(reply["user_id"]) == int(viewer_id)
                    or int(post["user_id"]) == int(viewer_id)
                ):
                    if st.button("Delete reply", key=f"profile_delete_reply_{reply['id']}"):
                        if delete_comment(reply["id"], viewer_id): st.toast("Reply deleted.")
                        st.rerun()
            with st.form(f"profile_reply_{post_id}_{comment['id']}", clear_on_submit=True):
                reply_text = st.text_input("Reply", key=f"profile_reply_text_{post_id}_{comment['id']}")
                if st.form_submit_button("Reply") and reply_text.strip():
                    add_comment(post_id, viewer_id, reply_text, parent_comment_id=int(comment["id"]))
                    st.rerun()

        with st.form(f"profile_comment_{post_id}", clear_on_submit=True):
            comment_text = st.text_input("Write a comment", key=f"profile_comment_text_{post_id}")
            if st.form_submit_button("Comment") and comment_text.strip():
                add_comment(post_id, viewer_id, comment_text)
                st.rerun()


# ============================================================
# FINDIT CAMPUS - FULL-STACK STREAMLIT APPLICATION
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

if "current_user" not in st.session_state:
    st.session_state.current_user = None

if "login_email" not in st.session_state:
    st.session_state.login_email = ""

if "login_password" not in st.session_state:
    st.session_state.login_password = ""

if "login_role" not in st.session_state:
    st.session_state.login_role = "Student"


def navigate(page_name: str):
    st.session_state.page = page_name


def logout():
    st.session_state.current_user = None
    st.session_state.page = "home"


# -------------------- DATABASE INITIALIZATION --------------------

@st.cache_resource
def ensure_database_initialized():
    return initialize_database()


database_ready = False
database_message = ""

try:
    ensure_database_initialized()
    database_ready = True
except Exception as exc:
    database_message = str(exc)


# -------------------- CUSTOM STYLE --------------------

st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700;800&display=swap');
    :root { color-scheme: dark; }
    html, body, [class*="css"] { font-family: 'DM Sans', sans-serif; }
    .stApp { background: #050505; color: #f5f5f5; }
    [data-testid="stHeader"] { background: rgba(5,5,5,.96); }
    [data-testid="stSidebar"] { background: #090909; border-right: 1px solid #242424; }
    [data-testid="stSidebar"] * { color: #f2f2f2; }
    [data-testid="stMain"] { background: #050505; }
    h1,h2,h3,h4,p,label,span,div { }
    .hero { padding: 62px 42px; border: 1px solid #292929; border-radius: 22px; background: #101010; margin: 18px 0 28px; }
    .eyebrow,.section-label { color: #bdbdbd; font-size: .76rem; font-weight: 800; letter-spacing: .16em; text-transform: uppercase; }
    .hero h1 { color: #fff; font-size: clamp(2.2rem,5vw,4rem); line-height: 1.08; margin: 14px 0; font-weight: 800; }
    .hero p,.feature-card p { color: #aaa; line-height: 1.65; }
    .feature-card { background: #101010; border: 1px solid #292929; border-radius: 16px; padding: 22px; min-height: 165px; margin-bottom: 14px; }
    .feature-card h3 { color: #fff; margin: 0 0 8px; font-size: 1.08rem; }
    .footer { border-top: 1px solid #292929; margin-top: 55px; padding: 24px 8px 12px; text-align: center; color: #888; font-size: .88rem; }
    div.stButton > button { border-radius: 10px; min-height: 42px; font-weight: 650; background: #111 !important; color: #fff !important; border: 1px solid #383838 !important; transition: background .15s ease,border-color .15s ease; }
    div.stButton > button:hover { background: #252525 !important; border-color: #777 !important; color: #fff !important; }
    div.stButton > button[kind="primary"],
    div.stButton > button[data-testid="baseButton-primary"],
    [data-testid="stBaseButton-primary"] { background: #f5f5f5 !important; color: #050505 !important; border: 1px solid #f5f5f5 !important; }
    div.stButton > button[kind="primary"]:hover,
    div.stButton > button[data-testid="baseButton-primary"]:hover,
    [data-testid="stBaseButton-primary"]:hover { background: #d8d8d8 !important; color: #050505 !important; }
    .community-rule { border-top: 1px solid #292929; margin: 8px 0 22px; }
    [data-testid="stMetric"], [data-testid="stForm"], [data-testid="stExpander"] { background: #101010; border: 1px solid #292929; border-radius: 14px; }
    [data-testid="stTextInput"] input, [data-testid="stTextArea"] textarea, [data-testid="stSelectbox"] > div > div, [data-testid="stMultiSelect"] > div > div { background: #101010 !important; color: #f5f5f5 !important; border-color: #383838 !important; }
    [data-testid="stFileUploader"] section { background: #101010; border: 1px dashed #444; }
    [data-testid="stTabs"] button { color: #aaa; }
    [data-testid="stTabs"] button[aria-selected="true"] { color: #fff; border-bottom-color: #fff; }
    hr { border-color: #292929 !important; }
    .social-heading { font-size: 2.55rem; font-weight: 800; letter-spacing: -.055em; color: #fff; margin: 0; }
    .social-subtitle { color: #999; margin: 6px 0 24px; }
    .social-panel { background: #0d0d0d; border: 1px solid #292929; border-radius: 16px; padding: 16px; }
    .social-nav-title { font-size: 1.05rem; font-weight: 800; letter-spacing: -.02em; margin-bottom: 12px; }
    .social-muted { color: #888; font-size: .88rem; }
    @media (max-width: 900px) { .social-heading { font-size: 1.8rem; } }
    </style>
    """,
    unsafe_allow_html=True,
)

# -------------------- FIRST-OPEN WELCOME ANIMATION --------------------
# Resolve the signed-in user before checking whether to show the intro.
current_user = st.session_state.current_user
# Display once per Streamlit browser session, on the public home page only.
if (
    current_user is None
    and st.session_state.page == "home"
    and not st.session_state.get("welcome_animation_shown", False)
):
    st.session_state.welcome_animation_shown = True
    st.markdown(
        """
        <style>
        @keyframes fic-intro-in {
            0% { opacity: 0; transform: translateY(18px) scale(.96); }
            22% { opacity: 1; transform: translateY(0) scale(1); }
            78% { opacity: 1; transform: translateY(0) scale(1); }
            100% { opacity: 0; transform: translateY(-8px) scale(1.02); visibility: hidden; }
        }
        @keyframes fic-ring {
            0% { transform: scale(.82); opacity: .45; }
            50% { transform: scale(1.08); opacity: 1; }
            100% { transform: scale(.82); opacity: .45; }
        }
        @keyframes fic-progress { from { width: 0; } to { width: 100%; } }
        .fic-welcome-overlay {
            position: fixed; inset: 0; z-index: 999999;
            display: flex; flex-direction: column; align-items: center; justify-content: center;
            background: radial-gradient(ellipse at center, #171717 0%, #080808 52%, #030303 100%);
            animation: fic-intro-in 5s ease forwards; pointer-events: none;
        }
        .fic-welcome-mark {
            width: 76px; height: 76px; border: 1px solid #777; border-radius: 24px;
            display: grid; place-items: center; color: #fff; font-size: 38px;
            box-shadow: 0 0 0 10px rgba(255,255,255,.035), 0 0 48px rgba(255,255,255,.12);
            animation: fic-ring 1.15s ease-in-out infinite;
        }
        .fic-welcome-title { margin-top: 24px; color: #fff; font-size: clamp(28px, 5vw, 42px);
            font-weight: 800; letter-spacing: -.055em; }
        .fic-welcome-sub { margin-top: 8px; color: #999; font-size: 11px;
            letter-spacing: .24em; font-weight: 700; }
        .fic-welcome-track { width: 150px; height: 2px; background: #292929; margin-top: 30px; overflow: hidden; }
        .fic-welcome-bar { height: 100%; background: #f5f5f5; animation: fic-progress 5s ease forwards; }
        @media (prefers-reduced-motion: reduce) {
            .fic-welcome-overlay, .fic-welcome-mark, .fic-welcome-bar { animation-duration: .01ms !important; }
        }
        </style>
        <div class="fic-welcome-overlay">
            <div class="fic-welcome-title">FindIt Campus</div>
            <div class="fic-welcome-mark" aria-label="FindIt Campus logo">
                <svg viewBox="0 0 64 64" width="48" height="48" role="img" aria-hidden="true">
                    <path d="M32 5C20.4 5 11 14.4 11 26c0 15.2 21 33 21 33s21-17.8 21-33C53 14.4 43.6 5 32 5Z" fill="none" stroke="currentColor" stroke-width="3.5"/>
                    <circle cx="32" cy="25" r="8" fill="none" stroke="currentColor" stroke-width="3.5"/>
                    <path d="M38 31 47 40" stroke="currentColor" stroke-width="3.5" stroke-linecap="round"/>
                </svg>
            </div>
            <div class="fic-welcome-sub">CONNECT · DISCOVER · REUNITE</div>
            <div class="fic-welcome-track"><div class="fic-welcome-bar"></div></div>
        </div>
        """,
        unsafe_allow_html=True,
    )


# -------------------- SIDEBAR NAVIGATION --------------------

current_user = st.session_state.current_user

with st.sidebar:
    st.markdown("## 🔎 FindIt Campus")
    st.caption("Your Campus. One Community.")
    st.divider()

    if current_user is None:
        if st.button("🏠  Home", use_container_width=True):
            navigate("home")
        if st.button("✨  Features", use_container_width=True):
            navigate("features")
        if st.button("🧭  How It Works", use_container_width=True):
            navigate("how")
        if st.button("ℹ️  About", use_container_width=True):
            navigate("about")
        st.divider()
        if st.button("📝  Register", use_container_width=True):
            navigate("register")
        if st.button("🔐  Login", use_container_width=True, type="primary"):
            navigate("login")
    else:
        unread = len(list_notifications(current_user["id"], unread_only=True))
        st.markdown(f"**{current_user['name']}**")
        st.caption(f"{current_user['role'].capitalize()} · {current_user.get('department') or 'Campus'}")
        st.divider()

        if st.button("📊  Dashboard", use_container_width=True):
            navigate("dashboard")
        if st.button("🔎  Lost & Found", use_container_width=True):
            navigate("lost_found")
        if st.button("🤖  AI Matches", use_container_width=True):
            navigate("matches")
        if st.button("📋  Claims", use_container_width=True):
            navigate("claims")
        if st.button("👥  Community", use_container_width=True):
            navigate("community")
        notif_label = f"🔔  Notifications ({unread})" if unread else "🔔  Notifications"
        if st.button(notif_label, use_container_width=True):
            navigate("notifications")
        if current_user["role"] == "admin":
            if st.button("🛡️  Admin Panel", use_container_width=True):
                navigate("admin")

        st.divider()
        if st.button("🚪  Sign Out", use_container_width=True):
            logout()
            st.rerun()

    st.divider()
    st.caption("Academic Project · 2026–27")


# -------------------- PUBLIC PAGES --------------------

if current_user is None and st.session_state.page == "home":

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

    if st.button("New to FindIt Campus? Create an account", use_container_width=True):
        navigate("register")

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


elif current_user is None and st.session_state.page == "features":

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


elif current_user is None and st.session_state.page == "how":

    st.markdown('<div class="section-label">SIMPLE PROCESS</div>', unsafe_allow_html=True)
    st.title("How FindIt Campus Works")

    steps = [
        ("01", "Access the platform", "Open FindIt Campus and explore the public platform."),
        ("02", "Create an account", "Register using your college email and wait for admin approval."),
        ("03", "Share information", "Publish community posts or lost-and-found reports."),
        ("04", "Discover matches", "Search reports and review AI-assisted suggestions."),
        ("05", "Connect and recover", "Submit an ownership claim and verify your item."),
    ]
    for number, title, description in steps:
        with st.container(border=True):
            st.markdown(f"### {number} — {title}")
            st.write(description)


elif current_user is None and st.session_state.page == "about":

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


elif current_user is None and st.session_state.page == "register":

    st.markdown('<div class="section-label">JOIN YOUR CAMPUS COMMUNITY</div>', unsafe_allow_html=True)
    st.title("Create your FindIt Campus account")
    st.write("Register as a student or faculty member. New accounts require administrator approval.")

    _, center, _ = st.columns([1, 1.7, 1])

    with center:
        with st.container(border=True):
            st.subheader("New Account Registration")

            with st.form("registration_form", clear_on_submit=False):
                full_name = st.text_input("Full Name", placeholder="Enter your full name")
                email = st.text_input("Email Address", placeholder="Enter your email")
                account_type = st.selectbox("Register As", ["Student", "Faculty"])
                department = st.text_input("Department", placeholder="Example: Computer Science and Engineering")
                password = st.text_input("Create Password", type="password", placeholder="Create a password")
                confirm_password = st.text_input("Confirm Password", type="password", placeholder="Re-enter your password")

                submitted = st.form_submit_button("Submit Registration", use_container_width=True, type="primary")

            if submitted:
                if password != confirm_password:
                    st.error("Passwords do not match.")
                else:
                    ok, msg, _ = register_user(
                        name=full_name,
                        email=email,
                        password=password,
                        role=account_type.lower(),
                        department=department,
                    )
                    if ok:
                        st.success(msg)
                    else:
                        st.error(msg)

            st.divider()
            st.write("Already have an account?")
            if st.button("Go to Login →", use_container_width=True):
                navigate("login")

    st.caption("Administrator accounts cannot be created through public registration.")


elif current_user is None and st.session_state.page == "login":

    st.markdown('<div class="section-label">WELCOME BACK</div>', unsafe_allow_html=True)
    st.title("Sign in to FindIt Campus")
    st.write("Access your campus community, opportunities and lost-and-found services.")

    _, center, _ = st.columns([1, 1.5, 1])

    with center:
        with st.container(border=True):
            st.subheader("Account Login")

            email = st.text_input("Email Address", placeholder="Enter your email", key="login_email")
            password = st.text_input("Password", type="password", placeholder="Enter your password", key="login_password")
            role = st.selectbox("Account Type", ["Student", "Faculty", "Administrator"], key="login_role")

            if st.button("Sign In", use_container_width=True, type="primary"):
                ok, msg, user = authenticate_user(email=email, password=password, expected_role=role)
                if ok and user:
                    st.session_state.current_user = user
                    st.session_state.page = "dashboard"
                    st.rerun()
                else:
                    st.error(msg)

            st.divider()
            st.write("New to FindIt Campus?")
            if st.button("Create a new account", use_container_width=True):
                navigate("register")
            st.caption("Selected account type: " + role)


# -------------------- AUTHENTICATED PAGES --------------------

elif current_user is not None:
    page = st.session_state.page
    if page in {"home", "features", "how", "about", "register", "login"}:
        page = "dashboard"
        st.session_state.page = "dashboard"

    if page == "dashboard":
        st.markdown('<div class="section-label">CAMPUS OVERVIEW</div>', unsafe_allow_html=True)
        st.title(f"Welcome, {current_user['name']}")

        stats = get_database_stats()
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Item Reports", stats["item_reports"])
        m2.metric("AI Matches", stats["match_results"])
        m3.metric("Community Posts", stats["posts"])
        m4.metric("Ownership Claims", stats["claims"])

        col1, col2 = st.columns(2)
        with col1:
            st.subheader("Recent Lost & Found Reports")
            recent_items = list_item_reports(limit=5)
            if not recent_items:
                st.info("No item reports submitted yet.")
            for item in recent_items:
                with st.container(border=True):
                    badge = "🔴 LOST" if item["report_type"] == "lost" else "🟢 FOUND"
                    st.markdown(f"**{badge} · {item['item_name']}** ({item['status']})")
                    st.caption(f"Location: {item['location']} · By {item['reporter_name']}")

        with col2:
            st.subheader("Recent Community Updates")
            recent_posts = list_posts(limit=20)
            recent_posts = [p for p in recent_posts if (lambda profile: profile and not profile.get("blocked") and (profile["profile_visibility"] == "public" or int(p["user_id"]) == int(current_user["id"]) or profile["viewer_follows"]))(get_community_profile(p["user_id"], current_user["id"]))][:5]
            if not recent_posts:
                st.info("No community posts yet.")
            for post in recent_posts:
                with st.container(border=True):
                    st.markdown(f"**[{post['post_type'].upper()}] {post['title']}**")
                    st.caption(f"By {post['author_name']} · ❤️ {post['like_count']} · 💬 {post['comment_count']}")

    elif page == "lost_found":
        st.markdown('<div class="section-label">LOST & FOUND SERVICES</div>', unsafe_allow_html=True)
        st.title("Lost & Found Center")

        tab_browse, tab_report = st.tabs(["Browse & Claim Items", "Submit New Report"])

        with tab_browse:
            f1, f2, f3 = st.columns([1.2, 1, 1])
            search_q = f1.text_input("Search items", placeholder="Name, brand, color, location...")
            type_filter = f2.selectbox("Report Type", ["All", "lost", "found"])
            cat_filter = f3.selectbox("Category", ["All", "Electronics", "ID & Cards", "Books & Notes", "Accessories", "Keys", "Other"])

            reports = list_item_reports(
                report_type=None if type_filter == "All" else type_filter,
                category=cat_filter,
                search=search_q,
            )

            if not reports:
                st.info("No matching reports found.")
            for item in reports:
                with st.container(border=True):
                    c1, c2 = st.columns([3, 1])
                    with c1:
                        badge = "🔴 LOST" if item["report_type"] == "lost" else "🟢 FOUND"
                        st.markdown(f"### {badge} — {item['item_name']}")
                        st.write(item["description"])
                        st.caption(
                            f"Category: {item.get('category') or 'N/A'} | Color: {item.get('color') or 'N/A'} | "
                            f"Brand: {item.get('brand') or 'N/A'} | Location: {item['location']} | Status: {item['status']}"
                        )
                        st.caption(f"Reported by {item['reporter_name']} ({item.get('reporter_department') or 'Campus'})")
                    with c2:
                        item_image_url = get_media_url(item.get("image_path"))
                        if item_image_url:
                            st.image(item_image_url, use_container_width=True)

                    if int(item["user_id"]) == int(current_user["id"]) or current_user.get("role") == "admin":
                        if st.button("🗑️ Delete Report", key=f"delete_report_{item['id']}"):
                            st.session_state[f"confirm_delete_report_{item['id']}"] = True
                        if st.session_state.get(f"confirm_delete_report_{item['id']}"):
                            st.warning("This also deletes related claims and AI matches.")
                            y, n = st.columns(2)
                            if y.button("Confirm delete", key=f"yes_report_{item['id']}", type="primary"):
                                if delete_item_report(item["id"], current_user["id"]): st.success("Report deleted.")
                                else: st.error("Deletion not permitted.")
                                st.session_state.pop(f"confirm_delete_report_{item['id']}", None); st.rerun()
                            if n.button("Cancel", key=f"no_report_{item['id']}"):
                                st.session_state.pop(f"confirm_delete_report_{item['id']}", None); st.rerun()

                    if item["status"] == "open" and item["user_id"] != current_user["id"]:
                        with st.expander("Submit Ownership / Return Claim"):
                            with st.form(f"claim_form_{item['id']}"):
                                details = st.text_area("Verification details (unique marks, contents, serial, etc.)")
                                if st.form_submit_button("Submit Claim", type="primary"):
                                    if not details.strip():
                                        st.error("Please provide verification details.")
                                    else:
                                        create_claim(item["id"], current_user["id"], details)
                                        st.success("Claim submitted! The reporter or an admin will review it.")
                   
                    elif item["user_id"] == current_user["id"] and item["status"] == "open":
                        if st.button("Mark Resolved", key=f"resolve_{item['id']}"):
                            update_item_report_status(
                                item["id"],
                                "resolved",
                                actor_id=current_user["id"],
                            )
                            st.rerun()

        with tab_report:
            with st.form("new_item_report_form", clear_on_submit=True):
                r_type = st.selectbox("Report Type", ["lost", "found"])
                item_name = st.text_input("Item Name", placeholder="e.g., Black Dell Laptop Charger")
                category = st.selectbox("Category", ["Electronics", "ID & Cards", "Books & Notes", "Accessories", "Keys", "Other"])
                col_a, col_b = st.columns(2)
                color = col_a.text_input("Color", placeholder="e.g., Black")
                brand = col_b.text_input("Brand", placeholder="e.g., Dell")
                location = st.text_input("Campus Location", placeholder="e.g., Main Library 2nd Floor")
                r_date = st.date_input("Date Lost/Found", value=date.today())
                description = st.text_area("Detailed Description", placeholder="Describe distinguishing features...")
                uploaded_img = st.file_uploader("Upload Photo (optional)", type=["png", "jpg", "jpeg", "webp"])

                if st.form_submit_button("Submit Report", type="primary", use_container_width=True):
                    if not item_name.strip() or not location.strip() or not description.strip():
                        st.error("Item name, location, and description are required.")
                    else:
                        img_path = None
                        if uploaded_img is not None:
                            try:
                                img_path = save_uploaded_image(uploaded_img, subfolder="items")
                            except ValueError as exc:
                                st.error(str(exc))
                                st.stop()
                        create_item_report(
                            user_id=current_user["id"],
                            report_type=r_type,
                            item_name=item_name,
                            description=description,
                            location=location,
                            category=category,
                            color=color or None,
                            brand=brand or None,
                            report_date=r_date.isoformat(),
                            image_path=img_path,
                        )
                        matches = compute_matches(min_score=0.20, notify_users=True)
                        st.success(f"Report submitted! AI matcher checked open reports ({len(matches)} match(es) recorded).")

    elif page == "matches":
        st.markdown('<div class="section-label">NLP SIMILARITY ENGINE</div>', unsafe_allow_html=True)
        st.title("AI-Assisted Match Suggestions")

        if st.button("Run AI Matcher Now", type="primary"):
            found = compute_matches(min_score=0.20, notify_users=True)
            st.success(f"Matching complete. {len(found)} match pair(s) evaluated.")

        user_filter = None if current_user["role"] == "admin" else current_user["id"]
        matches = list_match_results(user_id=user_filter)
        if not matches:
            st.info("No match suggestions available yet.")
        for m in matches:
            with st.container(border=True):
                st.markdown(
                    f"**Match #{m['id']} — {m['similarity_score']:.0%} similarity** · Status: `{m['status']}`"
                )
                st.write(f"🔴 **Lost:** {m['lost_item_name']} ({m['lost_location']}) — by {m['lost_user_name']}")
                st.write(f"🟢 **Found:** {m['found_item_name']} ({m['found_location']}) — by {m['found_user_name']}")
                if m.get("matching_details"):
                    st.caption(m["matching_details"])

                if m["status"] == "suggested":
                    b1, b2 = st.columns(2)
                    if b1.button("Accept Match", key=f"accept_m_{m['id']}"):
                        update_match_status(m["id"], "accepted", user_id=current_user["id"])
                        st.rerun()
                    if b2.button("Reject Match", key=f"reject_m_{m['id']}"):
                        update_match_status(m["id"], "rejected", user_id=current_user["id"])
                        st.rerun()

    
    elif page == "claims":
        st.markdown(
            '<div class="section-label">OWNERSHIP VERIFICATION</div>',
            unsafe_allow_html=True
        )
        st.title("Claims Management")

        is_admin = current_user["role"] == "admin"

        incoming_tab = "All Campus Claims" if is_admin else "Claims on My Reports"
        tab_in, tab_out = st.tabs([incoming_tab, "My Submitted Claims"])

        with tab_in:
            if is_admin:
                incoming = list_claims()
            else:
                incoming = list_claims(owner_id=current_user["id"])

            if not incoming:
                st.info("No incoming claims available.")

            for c in incoming:
                with st.container(border=True):
                    st.markdown(
                        f"**{c['item_name']}** ({c['report_type']}) "
                        f"— Status: `{c['status']}`"
                    )
                    st.write(
                        f"Claimant: {c['claimant_name']} "
                        f"({c['claimant_email']})"
                    )
                    st.write(f"Verification: {c['verification_details']}")

                    if c["status"] == "pending":
                        b1, b2 = st.columns(2)

                        if b1.button(
                            "Approve Claim",
                            key=f"app_c_{c['id']}",
                            type="primary"
                        ):
                            review_claim(c["id"], "approved", current_user["id"])
                            st.success("Claim approved.")
                            st.rerun()

                        if b2.button(
                            "Reject Claim",
                            key=f"rej_c_{c['id']}"
                        ):
                            review_claim(c["id"], "rejected", current_user["id"])
                            st.success("Claim rejected.")
                            st.rerun()

        with tab_out:
            outgoing = list_claims(claimant_id=current_user["id"])

            if not outgoing:
                st.info("You have not submitted any claims yet.")

            for c in outgoing:
                with st.container(border=True):
                    st.markdown(
                        f"**{c['item_name']}** — Status: `{c['status']}`"
                    )
                    st.write(f"Verification: {c['verification_details']}")

    elif page == "notifications":
        st.markdown('<div class="section-label">ALERTS & UPDATES</div>', unsafe_allow_html=True)
        st.title("Notifications")

        if st.button("Mark All as Read"):
            mark_notifications_read(current_user["id"])
            st.rerun()

        notifs = list_notifications(current_user["id"])
        if not notifs:
            st.info("You have no notifications.")
        for n in notifs:
            with st.container(border=True):
                status_icon = "🔵" if n["is_read"] == 0 else "⚪"
                st.markdown(f"{status_icon} **{n['title']}**")
                st.write(n["message"])
                st.caption(n["created_at"])
                if not n["is_read"] and st.button("Mark as read", key=f"read_notification_{n['id']}"):
                    mark_notifications_read(current_user["id"], n["id"])
                    st.rerun()

   
    elif page == "community":
        st.markdown('<div class="section-label">YOUR CAMPUS · YOUR NETWORK</div>', unsafe_allow_html=True)
        st.markdown('<div class="social-heading">Community</div>', unsafe_allow_html=True)
        st.markdown('<div class="social-subtitle">A private space to connect, share and discover what is happening on campus.</div>', unsafe_allow_html=True)

        if "community_view" not in st.session_state: st.session_state.community_view = "Feed"
        if "community_member_id" not in st.session_state: st.session_state.community_member_id = None
        views=["Feed","Stories","Reels","Explore","My Profile","Follow Requests","Messages","Saved Posts"]
        nav_labels={"Feed":"Home","Stories":"Stories","Reels":"Reels","Explore":"Explore","My Profile":"Profile","Follow Requests":"Requests","Messages":"Messages","Saved Posts":"Saved"}
        # Use the existing application sidebar for global navigation. Community
        # gets a compact horizontal sub-navigation instead of a second sidebar.
        nav_cols=st.columns(8, gap="small")
        for i, v in enumerate(views):
            with nav_cols[i]:
                if st.button(nav_labels[v],key=f"social_nav_{v}",use_container_width=True,type="primary" if st.session_state.community_view==v else "secondary"):
                    st.session_state.community_view=v
                    st.rerun()

        st.markdown('<div class="community-rule"></div>', unsafe_allow_html=True)
        view=st.session_state.community_view
        main, side=st.columns([2.35,0.9],gap="large")
        with main:
            if view=="My Profile":
                profile = get_community_profile(current_user["id"], current_user["id"])
                if not profile:
                    st.error("Your profile could not be loaded.")
                else:
                    own_posts = [
                        p for p in list_posts(limit=200)
                        if int(p["user_id"]) == int(current_user["id"])
                    ]
                    username_value = profile.get("username") or f"member{profile['id']}"
                    display_name = profile.get("name") or current_user.get("name", "Campus member")
                    bio_value = profile.get("bio") or "Add a short introduction about yourself."
                    avatar_path = profile.get("profile_image")
                    visibility = profile.get("profile_visibility") or "private"

                    st.markdown(
                        """
                        <style>
                        .profile-shell {max-width: 1050px; margin: 0 auto;}
                        .profile-topline {display:flex; align-items:center; justify-content:space-between;
                            border-bottom:1px solid #292929; padding:4px 0 18px; margin-bottom:24px;}
                        .profile-kicker {font-size:11px; letter-spacing:2px; color:#999; font-weight:800;}
                        .profile-hero {display:grid; grid-template-columns:190px 1fr; gap:34px;
                            align-items:center; padding:28px 26px; background:#0c0c0c;
                            border:1px solid #292929; border-radius:18px; margin-bottom:22px;}
                        .profile-avatar {width:150px; height:150px; border-radius:50%; object-fit:cover;
                            border:2px solid #eeeeee; display:block; margin:auto;}
                        .profile-avatar-fallback {width:150px; height:150px; border-radius:50%;
                            display:flex; align-items:center; justify-content:center; margin:auto;
                            background:#f1f1f1; color:#080808; font-size:46px; font-weight:800;}
                        .profile-name {font-size:30px; line-height:1.15; font-weight:800; color:#fff; margin:0 0 5px;}
                        .profile-handle {font-size:14px; color:#aaa; margin-bottom:16px;}
                        .profile-bio {font-size:15px; color:#e5e5e5; line-height:1.6; margin:16px 0 8px;}
                        .profile-meta {font-size:12px; color:#999; letter-spacing:.3px;}
                        .profile-stat {display:flex; gap:30px; flex-wrap:wrap; margin:12px 0;}
                        .profile-stat strong {font-size:19px; color:#fff; margin-right:5px;}
                        .profile-stat span {font-size:13px; color:#aaa;}
                        .profile-chip {display:inline-block; border:1px solid #555; border-radius:30px;
                            padding:5px 11px; color:#eee; font-size:11px; letter-spacing:.7px;}
                        .profile-section-title {font-size:13px; font-weight:800; letter-spacing:1.8px;
                            color:#aaa; padding:16px 0; border-bottom:1px solid #292929; margin-bottom:16px;}
                        .profile-post-card {background:#101010; border:1px solid #292929; border-radius:12px;
                            padding:13px; min-height:125px; margin-bottom:12px;}
                        .profile-post-title {font-size:15px; color:#fff; font-weight:700; margin-bottom:7px;}
                        .profile-post-copy {font-size:13px; color:#aaa; line-height:1.5;}
                        .profile-grid-heading {display:flex;justify-content:space-between;align-items:center;
                            border-top:1px solid #292929;padding-top:22px;margin:26px 0 16px;}
                        .profile-grid-meta {color:#999;font-size:12px;line-height:1.5;}
                        .profile-grid-empty {background:#0b0b0b;border:1px dashed #444;
                            border-radius:12px;padding:28px 12px;text-align:center;color:#aaa;}

                        @media(max-width:700px) {
                            .profile-hero {grid-template-columns:1fr; text-align:center; gap:18px;}
                            .profile-stat {justify-content:center; gap:15px;}
                            .profile-name {font-size:25px;}
                        }
                        </style>
                        <div class="profile-shell">
                          <div class="profile-topline">
                            <div><div class="profile-kicker">CAMPUS IDENTITY</div><div style="font-size:23px;font-weight:800;color:#fff;">My Profile</div></div>
                            <div class="profile-chip">""" + visibility.upper() + """ ACCOUNT</div>
                          </div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )

                    left_avatar, right_profile = st.columns([1, 3.5], gap="large")
                    with left_avatar:
                        avatar_url = get_media_url(avatar_path)
                        if avatar_url:
                            st.image(avatar_url, width=155)
                        else:
                            initials = "".join(part[0] for part in display_name.split()[:2]).upper() or "FC"
                            st.markdown(
                                f'<div class="profile-avatar-fallback">{initials}</div>',
                                unsafe_allow_html=True,
                            )
                    with right_profile:
                        st.markdown(
                            f'<div class="profile-name">{html.escape(str(display_name))}</div>'
                            f'<div class="profile-handle">@{html.escape(str(username_value))}</div>',
                            unsafe_allow_html=True,
                        )
                        stat_cols = st.columns(3)
                        stat_cols[0].metric("POSTS", profile.get("post_count", 0))
                        if stat_cols[1].button(
                            f"FOLLOWERS  ·  {profile.get('follower_count', 0)}",
                            key="open_my_followers",
                            use_container_width=True,
                        ):
                            st.session_state.community_view = "Followers"
                            st.rerun()
                        if stat_cols[2].button(
                            f"FOLLOWING  ·  {profile.get('following_count', 0)}",
                            key="open_my_following",
                            use_container_width=True,
                        ):
                            st.session_state.community_view = "Following"
                            st.rerun()
                        st.markdown(
                            f'<div class="profile-bio">{bio_value}</div>'
                            f'<div class="profile-meta">{profile.get("department") or "Campus"} · '
                            f'{str(profile.get("role") or "member").capitalize()}</div>',
                            unsafe_allow_html=True,
                        )
                        if visibility == "private":
                            st.caption("🔒 Private profile · Only approved followers can view your posts.")
                        else:
                            st.caption("Public profile · Approved campus members can view your posts.")

                    with st.expander("EDIT PROFILE & PRIVACY", expanded=False):
                        with st.form("edit_community_profile", clear_on_submit=False):
                            username = st.text_input(
                                "Username",
                                value=profile.get("username") or f"member{current_user['id']}",
                                help="3–24 characters: letters, numbers, dots and underscores.",
                            )
                            bio = st.text_area("Bio", value=profile.get("bio") or "", max_chars=300)
                            privacy = st.selectbox(
                                "Profile visibility",
                                ["private", "public"],
                                index=0 if visibility == "private" else 1,
                            )
                            avatar = st.file_uploader(
                                "Change profile picture",
                                type=["png", "jpg", "jpeg", "webp"],
                                key="community_avatar",
                            )
                            save_profile = st.form_submit_button("SAVE CHANGES", type="primary", use_container_width=True)
                        if save_profile:
                            try:
                                avatar_path_new = save_uploaded_image(avatar, subfolder="profiles") if avatar else None
                                update_community_profile(
                                    current_user["id"], username, bio, privacy, avatar_path_new
                                )
                                st.success("Profile updated successfully.")
                                st.rerun()
                            except Exception as exc:
                                st.error(str(exc))

                    st.markdown('<div class="profile-section-title">POSTS · YOUR CAMPUS ACTIVITY</div>', unsafe_allow_html=True)
                    if not own_posts:
                        st.markdown(
                        '<div class="profile-grid-heading"><strong>POSTS</strong>'
                        f'<span class="profile-grid-meta">{len(own_posts)} posts</span></div>',
                        unsafe_allow_html=True,
                    )
                    if not own_posts:
                        st.markdown(
                            '<div class="profile-grid-empty"><strong>Your story starts here.</strong>'
                            '<div style="margin-top:8px;">Your photos, videos and campus updates will appear here.</div></div>',
                            unsafe_allow_html=True,
                        )
                    else:
                        post_cols = st.columns(3, gap="small")
                        for index, post in enumerate(own_posts):
                            with post_cols[index % 3]:
                                with st.container(border=True):
                                    media_path = post.get("image_path")
                                    media_type = post.get("media_type") or ("image" if media_path else "none")
                                    media_url = get_media_url(media_path)
                                    if media_url:
                                        if media_type == "video":
                                            st.video(media_url)
                                            st.caption("▶ VIDEO")
                                        else:
                                            st.image(media_url, use_container_width=True)
                                    else:
                                        st.markdown(
                                            '<div class="profile-grid-empty" style="padding:24px 8px;">CAMPUS UPDATE</div>',
                                            unsafe_allow_html=True,
                                        )
                                    st.markdown(f"**{html.escape(str(post.get('title') or 'Campus update'))}**")
                                    description = post.get("description") or ""
                                    st.caption(description[:75] + ("…" if len(description) > 75 else ""))
                                    st.markdown(
                                        f'<div class="profile-grid-meta">♥ {post.get("like_count", 0)} · '
                                        f'{post.get("comment_count", 0)} comments</div>',
                                        unsafe_allow_html=True,
                                    )
                                    with st.expander("Post details"):
                                        st.write(description or "No description.")
                                        st.caption(f"Published: {post.get('created_at', 'Date unavailable')}")

                                    if st.button(
                                        "🗑️ Delete this post",
                                        key=f"profile_delete_post_{post['id']}",
                                        use_container_width=True,
                                    ):
                                        st.session_state[f"profile_confirm_delete_post_{post['id']}"] = True

                                    if st.session_state.get(f"profile_confirm_delete_post_{post['id']}"):
                                        st.warning(
                                            "This permanently deletes the post and its comments, "
                                            "likes, reshares and saved entries."
                                        )
                                        confirm_col, cancel_col = st.columns(2)
                                        if confirm_col.button(
                                            "Confirm delete",
                                            key=f"profile_yes_delete_post_{post['id']}",
                                            type="primary",
                                        ):
                                            if delete_post(post["id"], current_user["id"]):
                                                st.success("Your post was deleted.")
                                            else:
                                                st.error("Post deletion was not permitted.")
                                            st.session_state.pop(
                                                f"profile_confirm_delete_post_{post['id']}", None
                                            )
                                            st.rerun()
                                        if cancel_col.button(
                                            "Cancel",
                                            key=f"profile_no_delete_post_{post['id']}",
                                        ):
                                            st.session_state.pop(
                                                f"profile_confirm_delete_post_{post['id']}", None
                                            )
                                            st.rerun()

                                    render_profile_post_interactions(post, current_user["id"])

            elif view in ("Followers", "Following"):
                is_followers_view = view == "Followers"
                st.markdown(
                    f'<div class="profile-kicker">YOUR CAMPUS NETWORK</div>'
                    f'<div style="font-size:28px;font-weight:800;color:#fff;margin:4px 0 18px;">{view}</div>',
                    unsafe_allow_html=True,
                )
                people = (
                    list_followers(current_user["id"])
                    if is_followers_view
                    else list_following(current_user["id"])
                )
                if st.button("← Back to profile", key=f"back_to_profile_{view}"):
                    st.session_state.community_view = "My Profile"
                    st.rerun()

                if not people:
                    st.info(
                        "No followers yet. When campus members follow you, they will appear here."
                        if is_followers_view
                        else "You are not following anyone yet. Visit Explore to discover campus members."
                    )
                else:
                    st.caption(f"{len(people)} member{'s' if len(people) != 1 else ''}")
                    for person in people:
                        # Respect blocks in both directions; blocked accounts are not exposed
                        # as actionable profile links in either network list.
                        person_profile = get_community_profile(person["id"], current_user["id"])
                        if not person_profile or person_profile.get("blocked"):
                            continue
                        with st.container(border=True):
                            avatar_col, info_col, action_col = st.columns([0.7, 3.2, 1.2], gap="medium")
                            with avatar_col:
                                avatar = person.get("profile_image")
                                avatar_url = get_media_url(avatar)
                                if avatar_url:
                                    st.image(avatar_url, width=54)
                                else:
                                    initials = "".join(
                                        part[0] for part in (person.get("name") or "Member").split()[:2]
                                    ).upper() or "M"
                                    st.markdown(
                                        f'<div style="width:52px;height:52px;border-radius:50%;'
                                        f'background:#eee;color:#111;display:flex;align-items:center;'
                                        f'justify-content:center;font-weight:800;">{html.escape(initials)}</div>',
                                        unsafe_allow_html=True,
                                    )
                            with info_col:
                                st.markdown(f"**{html.escape(str(person.get('name') or 'Campus member'))}**")
                                st.caption(f"@{html.escape(str(person.get('username') or 'member' + str(person['id'])))}")
                            with action_col:
                                if st.button("View profile", key=f"network_profile_{view}_{person['id']}", use_container_width=True):
                                    st.session_state.community_member_id = person["id"]
                                    st.session_state.community_view = "Member Profile"
                                    st.rerun()

           
           
            elif view == "Stories":
                st.subheader("Campus Stories · 24 hours")
                st.caption(
                    "Photos and short videos disappear automatically "
                    "from the active story list after 24 hours."
                )

                with st.container(border=True):
                    # Keep this OUTSIDE the form so changing it reruns the page.
                    story_media_kind = st.selectbox(
                        "Story type",
                        ["Photo", "Video (max 60 seconds)"],
                        key="story_kind"
                    )

                    if story_media_kind == "Photo":
                        allowed_types = ["png", "jpg", "jpeg", "webp"]
                        upload_key = "story_upload_photo"
                    else:
                        allowed_types = ["mp4", "mov", "webm", "m4v"]
                        upload_key = "story_upload_video"

                    with st.form("create_story_form", clear_on_submit=True):
                        story_upload = st.file_uploader(
                            "Choose story media",
                            type=allowed_types,
                            key=upload_key
                        )

                        if story_media_kind != "Photo":
                            st.caption(
                                "Maximum video length: 60 seconds · "
                                "Maximum file size: 200 MB"
                            )

                        story_caption = st.text_input(
                            "Caption (optional)",
                            max_chars=180
                        )

                        story_submit = st.form_submit_button(
                            "POST STORY",
                            type="primary",
                            use_container_width=True
                        )

                    if story_submit:
                        if story_upload is None:
                            st.error("Choose a photo or video first.")
                        else:
                            try:
                                if story_media_kind == "Photo":
                                    story_path = save_uploaded_image(
                                        story_upload,
                                        subfolder="community_stories"
                                    )
                                    story_type = "image"
                                else:
                                    story_path = save_community_video(
                                        story_upload,
                                        max_seconds=60
                                    )
                                    story_type = "video"

                                create_story(
                                    current_user["id"],
                                    story_path,
                                    story_type,
                                    story_caption
                                )

                                st.success("Your story is live for 24 hours.")
                                st.rerun()

                            except Exception as exc:
                                st.error(str(exc))

                stories = list_active_stories(current_user["id"])

                if not stories:
                    st.info("No active stories yet. Share the first campus story.")

                for story in stories:
                    with st.container(border=True):
                        st.markdown(
                            f"**{html.escape(str(story.get('author_name') or 'Campus member'))}**"
                            f" · @{html.escape(str(story.get('username') or 'member'))}"
                        )

                        story_url = get_media_url(story.get("media_path"))
                        if story_url:
                            if story["media_type"] == "video":
                                st.video(story_url)
                            else:
                                st.image(story_url, use_container_width=True)

                        st.write(story.get("caption") or "")
                        st.caption(f"Expires: {story.get('expires_at')}")

            
            elif view == "Reels":
                st.subheader("Campus Reels")
                st.caption("Short videos shared by approved campus members.")

                all_posts = list_posts(limit=250)

                reel_posts = [
                    p for p in all_posts
                    if (
                        p.get("media_type") == "video"
                        or (
                            p.get("image_path")
                            and Path(p["image_path"]).suffix.lower()
                            in {".mp4", ".mov", ".webm", ".m4v"}
                        )
                    )
                ]

                visible_reels = []

                for reel in reel_posts:
                    author = get_community_profile(
                        reel["user_id"], current_user["id"]
                    )

                    if not author or author.get("blocked"):
                        continue

                    if not (
                        int(reel["user_id"]) == int(current_user["id"])
                        or author.get("profile_visibility") == "public"
                        or author.get("viewer_follows")
                    ):
                        continue

                    visible_reels.append((reel, author))

                if not visible_reels:
                    st.info(
                        "No videos available yet. Publish a video from the Home feed to see it here."
                    )

                for reel, author in visible_reels:
                    post_id = int(reel["id"])

                    with st.container(border=True):
                        st.markdown(
                            f"**{author.get('name', 'Campus member')}**"
                        )

                        st.caption(
                            f"{reel.get('created_at', '')} · "
                            f"{reel.get('category', 'Community')}"
                        )

                        video_path = reel.get("image_path")

                        video_url = get_media_url(video_path)
                        if video_url:
                            st.video(video_url)
                        else:
                            st.warning("Video file is unavailable.")

                        st.markdown(f"### {reel.get('title', '')}")
                        st.write(reel.get("description", ""))

                        # Like button and live count
                        liked = is_post_liked(
                            post_id, current_user["id"]
                        )

                        like_count = len(
                            list_post_likes(
                                post_id,
                                viewer_id=current_user["id"]
                            )
                        )

                        like_col, comment_col = st.columns(2)

                        if like_col.button(
                            ("♥ Liked" if liked else "♡ Like")
                            + f" · {like_count}",
                            key=f"reel_like_{post_id}",
                            use_container_width=True
                        ):
                            toggle_like(post_id, current_user["id"])
                            st.rerun()

                        comments = list_comments(post_id)

                        with comment_col:
                            st.caption(f"💬 Comments · {len(comments)}")

                        # Comments section
                        with st.expander(
                            f"View comments ({len(comments)})",
                            key=f"reel_comments_expander_{post_id}"
                        ):
                            if not comments:
                                st.caption("No comments yet. Start the discussion.")

                            for comment in comments:
                                if comment.get("parent_comment_id"):
                                    continue

                                st.markdown(
                                    f"**{comment.get('author_name', 'Member')}:** "
                                    f"{comment.get('comment_text', '')}"
                                )

                                # Display replies
                                for reply in comments:
                                    if (
                                        reply.get("parent_comment_id")
                                        and int(reply["parent_comment_id"])
                                        == int(comment["id"])
                                    ):
                                        st.markdown(
                                            f"↳ **{reply.get('author_name', 'Member')}:** "
                                            f"{reply.get('comment_text', '')}"
                                        )

                            with st.form(
                                f"reel_comment_form_{post_id}",
                                clear_on_submit=True
                            ):
                                comment_text = st.text_input(
                                    "Write a comment",
                                    key=f"reel_comment_input_{post_id}"
                                )

                                submitted = st.form_submit_button(
                                    "Post comment"
                                )

                                if submitted:
                                    if comment_text.strip():
                                        add_comment(
                                            post_id,
                                            current_user["id"],
                                            comment_text.strip()
                                        )
                                        st.success("Comment posted!")
                                        st.rerun()
                                    else:
                                        st.warning("Please enter a comment.")

                        st.divider()


            elif view=="Explore":
                st.subheader("Explore campus")
                q=st.text_input("Search members, posts, departments or topics",key="member_search")
                st.markdown("#### People")
                members=list_community_members(current_user['id'],q)
                for m in members:
                    if m.get('blocked'): continue
                    with st.container(border=True):
                        a,b=st.columns([3,1]); a.markdown(f"**{m['name']}** · @{m.get('username') or 'member'+str(m['id'])}"); a.caption(m.get('department') or 'Campus member')
                        if m['is_following']: b.caption("Following")
                        elif m.get('request_status')=='pending': b.caption("Requested")
                        else:
                            if b.button("Follow",key=f"follow_{m['id']}"):
                                result=request_follow(current_user['id'],m['id'])
                                st.toast("Follow request sent." if result=='requested' else "You are now following this member."); st.rerun()
                        if st.button("View profile",key=f"view_profile_{m['id']}"):
                            st.session_state.community_member_id=m['id']; st.session_state.community_view="Member Profile"; st.rerun()
                        if st.button("Message",key=f"message_member_{m['id']}"):
                            result=send_message_request(current_user['id'],m['id'])
                            st.toast("Message request sent." if result=='requested' else "Messaging is available."); st.session_state.community_view="Messages"; st.rerun()

                st.markdown("#### Posts and campus updates")
                explore_posts = list_posts(search=q.strip() or None, limit=50)
                found_posts = 0
                for explore_post in explore_posts:
                    p_profile = get_community_profile(explore_post["user_id"], current_user["id"])
                    if not p_profile or p_profile.get("blocked") or not (int(explore_post["user_id"]) == int(current_user["id"]) or p_profile.get("profile_visibility") == "public" or p_profile.get("viewer_follows")):
                        continue
                    found_posts += 1
                    with st.container(border=True):
                        st.markdown(f"**{html.escape(str(explore_post.get('title') or 'Campus post'))}** · {html.escape(str(explore_post.get('author_name') or 'Member'))}")
                        st.write(explore_post.get("description") or "")
                        explore_media_url = get_media_url(explore_post.get("image_path"))
                        if explore_media_url:
                            if explore_post.get("media_type") == "video": st.video(explore_media_url)
                            else: st.image(explore_media_url, use_container_width=True)
                if not found_posts: st.caption("No matching visible posts.")

            elif view=="Member Profile":
                member_id=st.session_state.community_member_id
                profile=get_community_profile(member_id,current_user['id']) if member_id else None
                if not profile or profile.get('blocked'): st.warning("This profile is unavailable.")
                else:
                    allowed=(profile['profile_visibility']=='public' or profile['viewer_follows'] or member_id==current_user['id'])
                    st.subheader(profile['name']+" · @"+(profile.get('username') or 'member'))
                    st.write(profile.get('bio') or "No bio yet.")
                    st.caption(f"{profile.get('department') or 'Campus'} · {profile['role'].capitalize()}")
                    st.write(f"{profile['follower_count']} followers · {profile['following_count']} following · {profile['post_count']} posts")
                    if not allowed:
                        st.info("🔒 This is a private profile. Send a follow request to see their posts.")
                    else:
                        member_posts = [
                            p for p in list_posts(limit=200)
                            if int(p["user_id"]) == int(member_id)
                        ]
                        st.markdown(
                            '<div class="profile-grid-heading"><strong>POSTS</strong>'
                            f'<span class="profile-grid-meta">{len(member_posts)} posts</span></div>',
                            unsafe_allow_html=True,
                        )
                        if not member_posts:
                            st.markdown(
                                '<div class="profile-grid-empty">This member has not published any posts yet.</div>',
                                unsafe_allow_html=True,
                            )
                        else:
                            member_cols = st.columns(3, gap="small")
                            for index, post in enumerate(member_posts):
                                with member_cols[index % 3]:
                                    with st.container(border=True):
                                        media_path = post.get("image_path")
                                        media_type = post.get("media_type") or ("image" if media_path else "none")
                                        media_url = get_media_url(media_path)
                                        if media_url:
                                            if media_type == "video":
                                                st.video(media_url)
                                                st.caption("▶ VIDEO")
                                            else:
                                                st.image(media_url, use_container_width=True)
                                        else:
                                            st.markdown(
                                                '<div class="profile-grid-empty" style="padding:24px 8px;">CAMPUS UPDATE</div>',
                                                unsafe_allow_html=True,
                                            )
                                        st.markdown(f"**{html.escape(str(post.get('title') or 'Campus update'))}**")
                                        description = post.get("description") or ""
                                        st.caption(description[:75] + ("…" if len(description) > 75 else ""))
                                        st.markdown(
                                            f'<div class="profile-grid-meta">♥ {post.get("like_count", 0)} · '
                                            f'{post.get("comment_count", 0)} comments</div>',
                                            unsafe_allow_html=True,
                                        )
                                        with st.expander("Post details"):
                                            st.write(description or "No description.")
                                            st.caption(f"Published: {post.get('created_at', 'Date unavailable')}")
                                        render_profile_post_interactions(post, current_user["id"])

                    if member_id!=current_user['id']:
                        if profile['viewer_follows']:
                            if st.button("Unfollow"): unfollow_user(current_user['id'],member_id); st.rerun()
                        else:
                            if st.button("Send follow request"): request_follow(current_user['id'],member_id); st.rerun()
                        if st.button("Send message request"):
                            result=send_message_request(current_user['id'],member_id); st.info("Message request sent." if result=='requested' else "You can message this member.")
                        if st.button("Block member"):
                            block_user(current_user['id'],member_id); st.warning("Member blocked."); st.rerun()

            elif view=="Follow Requests":
                st.markdown(
                    '<div class="profile-kicker">YOUR CAMPUS NETWORK</div>'
                    '<div style="font-size:28px;font-weight:800;color:#fff;margin:4px 0 18px;">Follow Requests</div>',
                    unsafe_allow_html=True,
                )
                incoming_tab, outgoing_tab = st.tabs(["Received", "Sent"])
                with incoming_tab:
                    st.caption("People who want to follow your private profile.")
                    incoming = list_follow_requests(current_user["id"])
                    if not incoming:
                        st.info("No pending follow requests.")
                    for req in incoming:
                        with st.container(border=True):
                            avatar_col, details_col, action_col = st.columns([0.7, 2.5, 1.8], gap="medium")
                            with avatar_col:
                                req_avatar_url = get_media_url(req.get("profile_image"))
                                if req_avatar_url:
                                    st.image(req_avatar_url, width=52)
                                else:
                                    st.markdown(
                                        '<div style="width:50px;height:50px;border-radius:50%;background:#eee;'
                                        'color:#111;display:flex;align-items:center;justify-content:center;font-weight:800;">FC</div>',
                                        unsafe_allow_html=True,
                                    )
                            with details_col:
                                st.markdown(f"**{html.escape(str(req.get('name') or 'Campus member'))}**")
                                st.caption(f"@{html.escape(str(req.get('username') or 'member'))}")
                                st.caption("Wants to follow your private profile.")
                            with action_col:
                                if st.button("ACCEPT", key=f"accept_follow_{req['id']}", use_container_width=True, type="primary"):
                                    if respond_follow_request(req["id"], current_user["id"], True):
                                        st.success("Follow request accepted.")
                                    else:
                                        st.warning("This request is no longer pending.")
                                    st.rerun()
                                if st.button("DECLINE", key=f"decline_follow_{req['id']}", use_container_width=True):
                                    if respond_follow_request(req["id"], current_user["id"], False):
                                        st.toast("Request declined.")
                                    st.rerun()

                with outgoing_tab:
                    st.caption("Requests you have sent to other campus members.")
                    outgoing = list_sent_follow_requests(current_user["id"])
                    if not outgoing:
                        st.info("You have no outgoing pending requests.")
                    for req in outgoing:
                        with st.container(border=True):
                            details_col, action_col = st.columns([3, 1.3], gap="medium")
                            with details_col:
                                st.markdown(f"**{html.escape(str(req.get('name') or 'Campus member'))}**")
                                st.caption(f"@{html.escape(str(req.get('username') or 'member'))}")
                                st.caption("Request pending · Private profile" if req.get("profile_visibility") == "private" else "Request pending")
                            with action_col:
                                if st.button("CANCEL", key=f"cancel_follow_{req['id']}", use_container_width=True):
                                    if cancel_follow_request(current_user["id"], req["id"]):
                                        st.toast("Follow request cancelled.")
                                    else:
                                        st.warning("This request could not be cancelled.")
                                    st.rerun()

            elif view=="Messages":
                unread_total = get_unread_message_count(current_user["id"])
                incoming_requests = list_message_requests(current_user["id"])
                outgoing_requests = list_sent_message_requests(current_user["id"])

                st.markdown(
                    """
                    <style>
                    .dm-heading{display:flex;align-items:flex-end;justify-content:space-between;
                        gap:12px;border-bottom:1px solid #292929;padding:4px 0 18px;margin-bottom:18px}
                    .dm-kicker{font-size:10px;letter-spacing:2px;font-weight:800;color:#999}
                    .dm-title{font-size:30px;font-weight:850;color:#fff;line-height:1.2}
                    .dm-subtitle{font-size:13px;color:#999;margin-top:5px}
                    .dm-person-card{background:#101010;border:1px solid #292929;border-radius:14px;
                        padding:13px 15px;margin-bottom:10px}
                    .dm-person-name{font-weight:750;color:#fff;font-size:14px}
                    .dm-person-handle{font-size:11px;color:#999;margin-top:3px}
                    .dm-chat-header{background:#101010;border:1px solid #292929;border-radius:14px;
                        padding:14px 16px;margin-bottom:16px}
                    .dm-chat-title{font-weight:800;color:#fff;font-size:16px}
                    .dm-chat-status{font-size:11px;color:#999;margin-top:4px}
                    .dm-thread{background:#080808;border:1px solid #252525;border-radius:16px;
                        padding:16px;min-height:230px;max-height:520px;overflow-y:auto;margin-bottom:14px}
                    .dm-row{display:flex;width:100%;margin:9px 0}
                    .dm-row.mine{justify-content:flex-end}
                    .dm-row.theirs{justify-content:flex-start}
                    .dm-bubble{max-width:78%;padding:10px 13px;border-radius:15px;
                        font-size:13px;line-height:1.5;overflow-wrap:anywhere;white-space:pre-wrap}
                    .dm-bubble.mine{background:#f1f1f1;color:#080808;border:1px solid #f1f1f1;
                        border-bottom-right-radius:4px}
                    .dm-bubble.theirs{background:#171717;color:#f3f3f3;border:1px solid #343434;
                        border-bottom-left-radius:4px}
                    .dm-sender{font-size:10px;font-weight:800;opacity:.65;margin-bottom:4px}
                    .dm-time{font-size:9px;opacity:.58;text-align:right;margin-top:5px}
                    .dm-empty{border:1px dashed #444;border-radius:14px;text-align:center;
                        padding:34px 16px;color:#999;background:#0c0c0c}
                    div.stButton>button[kind="primary"],div.stFormSubmitButton>button[kind="primary"]{
                        background:#f2f2f2!important;color:#080808!important;border:1px solid #f2f2f2!important}
                    div.stButton>button[kind="primary"]:hover,div.stFormSubmitButton>button[kind="primary"]:hover{
                        background:#dcdcdc!important;color:#000!important;border-color:#dcdcdc!important}
                    </style>
                    <div class="dm-heading">
                      <div><div class="dm-kicker">FINDIT CAMPUS · PRIVATE CHAT</div>
                      <div class="dm-title">Messages</div>
                      <div class="dm-subtitle">Conversations with approved campus members.</div></div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

                request_tab, sent_tab = st.tabs([
                    f"Requests · {len(incoming_requests)}",
                    f"Sent · {len(outgoing_requests)}",
                ])
                with request_tab:
                    if not incoming_requests:
                        st.caption("No pending message requests.")
                    for request in incoming_requests:
                        with st.container(border=True):
                            avatar_col, detail_col, buttons_col = st.columns([0.65, 2.6, 1.5])
                            with avatar_col:
                                request_avatar_url = get_media_url(request.get("profile_image"))
                                if request_avatar_url:
                                    st.image(request_avatar_url, width=48)
                                else:
                                    st.markdown("**FC**")
                            with detail_col:
                                st.markdown(f"**{html.escape(str(request.get('name') or 'Campus member'))}**")
                                st.caption(f"@{html.escape(str(request.get('username') or 'member'))} · wants to message you")
                            with buttons_col:
                                if st.button("ACCEPT", key=f"accept_msg_{request['id']}", type="primary", use_container_width=True):
                                    respond_message_request(request["id"], current_user["id"], True)
                                    st.rerun()
                                if st.button("DECLINE", key=f"decline_msg_{request['id']}", use_container_width=True):
                                    respond_message_request(request["id"], current_user["id"], False)
                                    st.rerun()

                with sent_tab:
                    if not outgoing_requests:
                        st.caption("You have no pending outgoing message requests.")
                    for request in outgoing_requests:
                        with st.container(border=True):
                            detail_col, action_col = st.columns([3, 1])
                            with detail_col:
                                st.markdown(f"**{html.escape(str(request.get('name') or 'Campus member'))}**")
                                st.caption(f"@{html.escape(str(request.get('username') or 'member'))} · Request pending")
                            with action_col:
                                if st.button("CANCEL", key=f"cancel_msg_request_{request['id']}", use_container_width=True):
                                    cancel_message_request(current_user["id"], request["id"])
                                    st.rerun()

                st.markdown(
                    '<div style="font-size:19px;font-weight:800;color:#fff;margin:22px 0 4px">Your conversations</div>',
                    unsafe_allow_html=True,
                )
                refresh_chat_col, refresh_note_col = st.columns([1, 3])
                with refresh_chat_col:
                    if st.button("↻ Refresh chat", key="refresh_chat_all", use_container_width=True):
                        st.rerun()
                with refresh_note_col:
                    st.caption("Refresh to fetch new messages. This version uses polling-by-refresh, not push/WebSocket delivery.")
                conversations = list_conversations(current_user["id"])
                if not conversations:
                    st.markdown(
                        '<div class="dm-empty">No conversations yet.<br><span style="font-size:12px">Visit a campus member profile and send a message request.</span></div>',
                        unsafe_allow_html=True,
                    )
                else:
                    labels = {}
                    for conversation in conversations:
                        unread = get_unread_message_count(current_user["id"], conversation["other_id"])
                        name = conversation.get("name") or "Campus member"
                        handle = conversation.get("username") or "member"
                        preview = str(conversation.get("last_message") or "Start a conversation")
                        preview = preview.replace("\n", " ")[:34]
                        label = f"{name} · @{handle}"
                        if unread:
                            label += f"  ({unread} unread)"
                        label += f"\n{preview}"
                        labels[label] = conversation["other_id"]

                    chat_list_col, chat_col = st.columns([1.0, 2.35], gap="large")
                    with chat_list_col:
                        st.caption(f"{len(conversations)} conversations · {unread_total} unread")
                        selected_label = st.radio(
                            "CONVERSATIONS",
                            list(labels.keys()),
                            key="active_conversation_label",
                            label_visibility="collapsed",
                        )
                        other_id = labels[selected_label]
                        selected_person = next(c for c in conversations if int(c["other_id"]) == int(other_id))
                        st.markdown('<div class="dm-person-card">', unsafe_allow_html=True)
                        selected_avatar_url = get_media_url(selected_person.get("profile_image"))
                        if selected_avatar_url:
                            st.image(selected_avatar_url, width=64)
                        st.markdown(
                            f'<div class="dm-person-name">{html.escape(str(selected_person.get("name") or "Campus member"))}</div>'
                            f'<div class="dm-person-handle">@{html.escape(str(selected_person.get("username") or "member"))}</div>',
                            unsafe_allow_html=True,
                        )
                        st.markdown('</div>', unsafe_allow_html=True)
                        if st.button("↻ REFRESH INBOX", key="refresh_dm_inbox", use_container_width=True):
                            st.rerun()

                    with chat_col:
                        selected_person = next(c for c in conversations if int(c["other_id"]) == int(other_id))
                        person_name = html.escape(str(selected_person.get("name") or "Campus member"))
                        person_handle = html.escape(str(selected_person.get("username") or "member"))
                        st.markdown(
                            f'<div class="dm-chat-header"><div class="dm-chat-title">{person_name}</div>'
                            f'<div class="dm-chat-status">@{person_handle} · Private conversation</div></div>',
                            unsafe_allow_html=True,
                        )
                        messages = list_direct_messages(current_user["id"], other_id)
                        if not messages:
                            st.markdown(
                                '<div class="dm-empty">This conversation is ready.<br><span style="font-size:12px">Send the first message below.</span></div>',
                                unsafe_allow_html=True,
                            )
                        else:
                            st.markdown('<div class="dm-thread">', unsafe_allow_html=True)
                            for message in messages:
                                own_message = int(message["sender_id"]) == int(current_user["id"])
                                bubble_side = "mine" if own_message else "theirs"
                                sender = "You" if own_message else html.escape(str(message.get("sender_name") or "Member"))
                                body = html.escape(str(message.get("message_text") or "")).replace("\n", "<br>")
                                timestamp = html.escape(str(message.get("created_at") or ""))
                                st.markdown(
                                    f'<div class="dm-row {bubble_side}"><div class="dm-bubble {bubble_side}">'
                                    f'<div class="dm-sender">{sender}</div>{body}'
                                    f'<div class="dm-time">{timestamp}</div></div></div>',
                                    unsafe_allow_html=True,
                                )
                            st.markdown('</div>', unsafe_allow_html=True)

                        with st.form("send_direct_message_form", clear_on_submit=True):
                            message_text = st.text_area(
                                "Message",
                                max_chars=4000,
                                height=85,
                                placeholder="Write a message…",
                                label_visibility="collapsed",
                            )
                            with st.expander("Share a campus post"):
                                shareable_posts = list_posts(limit=100)
                                own_or_visible_posts = []
                                for post in shareable_posts:
                                    author_profile = get_community_profile(post["user_id"], current_user["id"])
                                    if author_profile and not author_profile.get("blocked") and (
                                        int(post["user_id"]) == int(current_user["id"])
                                        or author_profile.get("profile_visibility") == "public"
                                        or author_profile.get("viewer_follows")
                                    ):
                                        own_or_visible_posts.append(post)
                                post_options = {"Don't share a post": None}
                                for post in own_or_visible_posts:
                                    post_options[f"{post.get('title') or 'Campus post'} · #{post['id']}"] = post
                                selected_post_label = st.selectbox("Choose a post", list(post_options.keys()))
                            send_button = st.form_submit_button("SEND MESSAGE", type="primary", use_container_width=True)
                        if send_button:
                            try:
                                final_text = message_text.strip()
                                shared_post = post_options[selected_post_label]
                                if shared_post:
                                    share_text = (
                                        f"Shared campus post: {shared_post.get('title') or 'Campus update'}\n"
                                        f"{shared_post.get('description') or ''}"
                                    )
                                    final_text = (final_text + "\n\n" if final_text else "") + share_text
                                if not final_text:
                                    st.warning("Write a message or choose a post to share.")
                                else:
                                    send_direct_message(current_user["id"], other_id, final_text)
                                    st.rerun()
                            except Exception as exc:
                                st.error(str(exc))

                st.caption("Use Refresh Inbox or interact with the page to check for new messages. Automatic push delivery is not enabled yet.")

            elif view=="Saved Posts":
                st.subheader("Saved posts")
                saved=list_saved_posts(current_user['id'])
                saved=[p for p in saved if (lambda profile: profile and not profile.get("blocked") and (profile["profile_visibility"] == "public" or int(p["user_id"]) == int(current_user["id"]) or profile["viewer_follows"]))(get_community_profile(p["user_id"], current_user["id"]))]
                if not saved: st.info("No saved posts yet.")
                for p in saved:
                    with st.container(border=True): st.markdown(f"**{p['title']}** · {p['author_name']}"); st.write(p['description'])

            else: # Feed
                st.markdown(
                    '<div class="section-label">CAMPUS COMMUNITY</div>'
                    '<div class="social-heading">Campus Feed</div>'
                    '<div class="social-subtitle">Share updates, discoveries and opportunities with your campus.</div>',
                    unsafe_allow_html=True,
                )
                with st.container(border=True):
                    with st.form("community_create_post_form", clear_on_submit=True):
                        title = st.text_input("Post title", placeholder="Give your post a title")
                        description = st.text_area("Your update", height=110, placeholder="What would you like to share?")
                        c1, c2 = st.columns(2)
                        category = c1.selectbox("Category", ["Community", "Announcement", "Internship", "Job", "Course", "Workshop"])
                        media_kind = c2.selectbox("Media type", ["No media", "Photo", "Video (max 60 seconds)"])
                        upload = None
                        if media_kind == "Photo":
                            upload = st.file_uploader("Choose a photo", type=["png", "jpg", "jpeg", "webp"], key="community_photo_upload")
                        elif media_kind == "Video (max 60 seconds)":
                            upload = st.file_uploader("Choose a video", type=["mp4", "mov", "webm", "m4v"], key="community_video_upload")
                            st.caption("Maximum video length: 60 seconds · Maximum file size: 200 MB")
                        allow_reshare = st.checkbox("Allow other members to reshare this post", value=True)
                        publish = st.form_submit_button("PUBLISH POST", type="primary", use_container_width=True)

                    if publish:
                        if not title.strip() or not description.strip():
                            st.error("Add both a title and an update before publishing.")
                        else:
                            try:
                                media_path = None
                                media_type = "none"
                                if upload and media_kind == "Photo":
                                    media_path = save_uploaded_image(upload, subfolder="community")
                                    media_type = "image"
                                elif upload and media_kind.startswith("Video"):
                                    media_path = save_community_video(upload)
                                    media_type = "video"
                                elif media_kind != "No media":
                                    st.error("Choose a file before publishing.")
                                    st.stop()
                                create_post(
                                    current_user["id"], category.lower(), title, description,
                                    category, media_path, media_type=media_type,
                                    allow_reshare=allow_reshare
                                )
                                st.success("Your post has been published.")
                                st.rerun()
                            except Exception as exc:
                                st.error(str(exc))

                filter_col, search_col = st.columns([1, 2])
                selected_category = filter_col.selectbox(
                    "Filter feed", ["All", "Community", "Announcement", "Internship", "Job", "Course", "Workshop"]
                )
                search_term = search_col.text_input("Search campus posts", placeholder="Search titles, updates or categories")
                feed = list_posts(
                    post_type=selected_category.lower() if selected_category != "All" else None,
                    search=search_term.strip() or None,
                    limit=150,
                )
                visible = []
                for post in feed:
                    author = get_community_profile(post["user_id"], current_user["id"])
                    if author and not author.get("blocked") and (
                        author["profile_visibility"] == "public"
                        or int(post["user_id"]) == int(current_user["id"])
                        or author["viewer_follows"]
                    ):
                        visible.append(post)

                if not visible:
                    st.info("No posts match this feed yet. Follow campus members or publish the first update.")
                saved_ids = {int(x["id"]) for x in list_saved_posts(current_user["id"])}
                for post in visible:
                    with st.container(border=True):
                        head_col, menu_col = st.columns([5, 1])
                        with head_col:
                            st.markdown(f"**{html.escape(str(post.get('author_name') or 'Campus member'))}** · {html.escape(str(post.get('author_department') or 'Campus'))}")
                            st.caption(f"{post.get('created_at', '')} · {post.get('category') or post.get('post_type', 'Community')}")
                        with menu_col:
                            if int(post["user_id"]) == int(current_user["id"]) or current_user.get("role") == "admin":
                                if st.button("🗑️ Delete post", key=f"delete_post_{post['id']}"):
                                    st.session_state[f"confirm_delete_post_{post['id']}"] = True
                                if st.session_state.get(f"confirm_delete_post_{post['id']}"):
                                    st.warning("This permanently removes the post, comments, likes, reshares and saves.")
                                    y, n = st.columns(2)
                                    if y.button("Confirm delete", key=f"yes_post_{post['id']}", type="primary"):
                                        if delete_post(post["id"], current_user["id"]): st.success("Post deleted.")
                                        else: st.error("Deletion not permitted.")
                                        st.session_state.pop(f"confirm_delete_post_{post['id']}", None); st.rerun()
                                    if n.button("Cancel", key=f"no_post_{post['id']}"):
                                        st.session_state.pop(f"confirm_delete_post_{post['id']}", None); st.rerun()
                        st.markdown(f"### {html.escape(str(post.get('title') or 'Campus update'))}")
                        st.write(post.get("description") or "")

                        media_path = post.get("image_path")
                        media_type = post.get("media_type") or ("image" if media_path else "none")
                        media_url = get_media_url(media_path)
                        if media_url:
                            if media_type == "video":
                                st.video(media_url)
                            else:
                                st.image(media_url, use_container_width=True)

                        if post.get("reshare_count"):
                            st.caption(f"↻ {post['reshare_count']} reshares")
                        like_col, comment_col, save_col, share_col = st.columns(4)
                        liked = is_post_liked(post["id"], current_user["id"])
                        if like_col.button(("♥ Liked" if liked else "♡ Like") + f" · {post['like_count']}", key=f"feed_like_{post['id']}", use_container_width=True):
                            toggle_like(post["id"], current_user["id"])
                            st.rerun()
                        if comment_col.button(f"Comments · {post['comment_count']}", key=f"feed_comments_{post['id']}", use_container_width=True):
                            st.session_state[f"show_comments_{post['id']}"] = not st.session_state.get(f"show_comments_{post['id']}", False)
                        if save_col.button("Saved" if int(post["id"]) in saved_ids else "Save", key=f"feed_save_{post['id']}", use_container_width=True):
                            toggle_saved_post(current_user["id"], post["id"])
                            st.rerun()
                        if int(post["user_id"]) != int(current_user["id"]) and post.get("allow_reshare", 1):
                            if share_col.button("Reshare", key=f"feed_reshare_{post['id']}", use_container_width=True):
                                if reshare_post(post["id"], current_user["id"]):
                                    st.toast("Post reshared to your campus network.")
                                else:
                                    st.warning("This post cannot be reshared.")
                                st.rerun()
                        elif not post.get("allow_reshare", 1):
                            share_col.caption("Reshare off")

                        if st.session_state.get(f"show_comments_{post['id']}", False):
                            with st.container(border=True):
                                comments = list_comments(post["id"])
                                top_level = [c for c in comments if not c.get("parent_comment_id")]
                                replies_by_parent = {}
                                for comment in comments:
                                    if comment.get("parent_comment_id"):
                                        replies_by_parent.setdefault(int(comment["parent_comment_id"]), []).append(comment)
                                if not comments:
                                    st.caption("No comments yet. Start the discussion.")
                                for comment in top_level:
                                    st.markdown(f"**{html.escape(str(comment.get('author_name') or 'Member'))}:** {html.escape(str(comment.get('comment_text') or ''))}")
                                    if (
                                        int(comment["user_id"]) == int(current_user["id"])
                                        or int(post["user_id"]) == int(current_user["id"])
                                        or current_user.get("role") == "admin"
                                    ):
                                        if st.button("Delete comment", key=f"delete_comment_{comment['id']}"):
                                            if delete_comment(comment["id"], current_user["id"]): st.toast("Comment deleted.")
                                            else: st.error("Deletion not permitted.")
                                            st.rerun()
                                    for reply in replies_by_parent.get(int(comment["id"]), []):
                                        st.markdown(
                                            f"&nbsp;&nbsp;↳ **{html.escape(str(reply.get('author_name') or 'Member'))}:** {html.escape(str(reply.get('comment_text') or ''))}",
                                            unsafe_allow_html=True,
                                        )
                                        if (
                                            int(reply["user_id"]) == int(current_user["id"])
                                            or int(post["user_id"]) == int(current_user["id"])
                                            or current_user.get("role") == "admin"
                                        ):
                                            if st.button("Delete reply", key=f"delete_reply_{reply['id']}"):
                                                if delete_comment(reply["id"], current_user["id"]): st.toast("Reply deleted.")
                                                else: st.error("Deletion not permitted.")
                                                st.rerun()
                                    with st.form(f"reply_form_{post['id']}_{comment['id']}", clear_on_submit=True):
                                        reply_text = st.text_input("Reply", key=f"reply_text_{post['id']}_{comment['id']}")
                                        reply_submit = st.form_submit_button("Reply")
                                    if reply_submit and reply_text.strip():
                                        add_comment(post["id"], current_user["id"], reply_text, parent_comment_id=comment["id"])
                                        st.rerun()
                                with st.form(f"comment_form_{post['id']}", clear_on_submit=True):
                                    comment_text = st.text_input("Write a comment", key=f"comment_text_{post['id']}")
                                    submit_comment = st.form_submit_button("Comment")
                                if submit_comment and comment_text.strip():
                                    add_comment(post["id"], current_user["id"], comment_text)
                                    st.rerun()


        with side:
            with st.container(border=True):
                st.markdown("### 🔥 Trending")
                trending=[p for p in list_posts(limit=50) if (lambda profile: profile and not profile.get("blocked") and (profile["profile_visibility"] == "public" or int(p["user_id"]) == int(current_user["id"]) or profile["viewer_follows"]))(get_community_profile(p["user_id"], current_user["id"]))]
                for trend in sorted(trending,key=lambda x:x.get('like_count',0),reverse=True)[:5]:
                    st.write(f"**{trend['title']}**")
                    st.caption(f"{trend['like_count']} likes · {trend['comment_count']} comments")
            with st.container(border=True):
                st.markdown("### 🔒 Privacy")
                st.caption("Profiles are private by default. Only approved followers can view private members’ posts. Message requests require acceptance before chat.")
            with st.container(border=True):
                st.markdown("### Campus Guidelines")
                st.caption("Respect privacy. Do not share personal or sensitive information without permission.")

    elif page == "admin":
        if current_user["role"] != "admin":
            st.error("Administrator access required.")
            st.stop()

        st.markdown(
            '<div class="section-label">PLATFORM ADMINISTRATION</div>',
            unsafe_allow_html=True
        )
        st.title("Admin Control Panel")

        t_users, t_posts, t_claims, t_logs = st.tabs([
            "User Approvals",
            "Post Moderation",
            "All Claims",
            "Analytics & Logs"
        ])

        # ---------------- USER APPROVALS ----------------
        with t_users:
            pending_users = list_users(account_status="pending")

            st.subheader(f"Pending Approvals ({len(pending_users)})")

            if not pending_users:
                st.info("No pending user approvals.")

            for u in pending_users:
                with st.container(border=True):
                    st.markdown(
                        f"**{u['name']}** ({u['email']}) — "
                        f"{u['role']} · {u.get('department') or 'N/A'}"
                    )

                    b1, b2 = st.columns(2)

                    if b1.button(
                        "Approve",
                        key=f"appr_u_{u['id']}",
                        type="primary"
                    ):
                        update_user_status(
                            u["id"],
                            "approved",
                            is_active=1,
                            admin_id=current_user["id"]
                        )
                        st.rerun()

                    if b2.button(
                        "Reject",
                        key=f"rej_u_{u['id']}"
                    ):
                        update_user_status(
                            u["id"],
                            "rejected",
                            is_active=0,
                            admin_id=current_user["id"]
                        )
                        st.rerun()

            st.divider()
            st.subheader("All Users")

            all_users = list_users()

            if all_users:
                st.dataframe(
                    pd.DataFrame(all_users),
                    use_container_width=True
                )
                st.markdown("#### Permanently Remove an Account")
                st.warning("This permanently deletes the selected account and its posts, comments, reports, messages, follows and related records. This cannot be undone.")
                removable_users = [u for u in all_users if int(u["id"]) != int(current_user["id"])]
                if not removable_users:
                    st.info("There are no other accounts available to remove.")
                else:
                    user_labels = {
                        f"{u['name']} · {u['email']} · {u['role']} · {u['account_status']} · ID {u['id']}": u
                        for u in removable_users
                    }
                    selected_label = st.selectbox("Select account", list(user_labels), key="admin_delete_user_select")
                    selected_user = user_labels[selected_label]
                    confirm_key = f"admin_confirm_delete_user_{selected_user['id']}"
                    if st.button("🗑️ Delete selected account", key="admin_delete_user_start", type="secondary"):
                        st.session_state[confirm_key] = True
                    if st.session_state.get(confirm_key):
                        st.error(f"Confirm permanent deletion of {selected_user['name']} ({selected_user['email']})?")
                        confirm_text = st.text_input("Type DELETE to confirm", key=f"admin_delete_user_text_{selected_user['id']}")
                        if st.button("Confirm permanent account deletion", key=f"admin_delete_user_confirm_{selected_user['id']}", type="primary"):
                            if confirm_text.strip() != "DELETE":
                                st.error("Type DELETE exactly to confirm.")
                            else:
                                deleted = delete_user_account(selected_user["id"], current_user["id"])
                                if deleted:
                                    st.success("Account permanently deleted.")
                                    st.session_state.pop(confirm_key, None)
                                    st.rerun()
                                else:
                                    st.error("Account could not be deleted. The last active administrator and your own account cannot be deleted.")
            else:
                st.info("No users found.")

        # ---------------- POST MODERATION ----------------
        with t_posts:
            st.subheader("Community Post Moderation")

            posts = list_posts(limit=100)

            if not posts:
                st.info(
                    "No community posts are available for moderation yet."
                )

            for p in posts:
                with st.container(border=True):
                    st.markdown(
                        f"**[{p['post_type'].upper()}] {p['title']}** "
                        f"— by {p['author_name']}"
                    )

                    if p.get("content"):
                        st.write(p["content"])

                    st.caption(
                        f"Likes: {p.get('like_count', 0)} · "
                        f"Comments: {p.get('comment_count', 0)} · "
                        f"Status: {p.get('status', 'active')}"
                    )

                    if p.get("status") != "hidden":
                        if st.button(
                            "Hide Post",
                            key=f"hide_p_{p['id']}"
                        ):
                            update_post_status(
                                p["id"],
                                "hidden",
                                admin_id=current_user["id"]
                            )
                            st.success("Post hidden.")
                            st.rerun()

                    if st.button("🗑️ Permanently delete post", key=f"admin_delete_post_{p['id']}"):
                        st.session_state[f"admin_confirm_delete_post_{p['id']}"] = True
                    if st.session_state.get(f"admin_confirm_delete_post_{p['id']}"):
                        st.warning("This also deletes comments, likes, reshares and saved references.")
                        if st.button("Confirm permanent deletion", key=f"admin_yes_delete_post_{p['id']}", type="primary"):
                            if delete_post(p["id"], current_user["id"]): st.success("Post permanently deleted.")
                            else: st.error("Could not delete this post.")
                            st.session_state.pop(f"admin_confirm_delete_post_{p['id']}", None); st.rerun()

        # ---------------- ALL CLAIMS ----------------
        with t_claims:
            st.subheader("All Ownership Claims")

            all_claims = list_claims()

            if not all_claims:
                st.info("No ownership claims available.")

            for c in all_claims:
                with st.container(border=True):
                    st.markdown(
                        f"**{c['item_name']}** — "
                        f"Claimant: {c['claimant_name']} · "
                        f"Status: `{c['status']}`"
                    )

                    st.write(c["verification_details"])

                    if c["status"] == "pending":
                        b1, b2 = st.columns(2)

                        if b1.button(
                            "Approve",
                            key=f"adm_app_c_{c['id']}",
                            type="primary"
                        ):
                            success = review_claim(
                                c["id"],
                                "approved",
                                current_user["id"]
                            )

                            if success:
                                st.success("Claim approved.")
                            else:
                                st.error("Unable to approve this claim.")

                            st.rerun()

                        if b2.button(
                            "Reject",
                            key=f"adm_rej_c_{c['id']}"
                        ):
                            success = review_claim(
                                c["id"],
                                "rejected",
                                current_user["id"]
                            )

                            if success:
                                st.success("Claim rejected.")
                            else:
                                st.error("Unable to reject this claim.")

                            st.rerun()

        # ---------------- ANALYTICS & LOGS ----------------
        with t_logs:
            st.subheader("Platform Analytics")

            try:
                stats = get_database_stats()

                if stats:
                    df_stats = pd.DataFrame([
                        {"Table": table, "Records": count}
                        for table, count in stats.items()
                    ])

                    st.plotly_chart(
                        px.bar(
                            df_stats,
                            x="Table",
                            y="Records",
                            title="Database Records Overview",
                            text="Records"
                        ),
                        use_container_width=True
                    )

                    st.dataframe(
                        df_stats,
                        use_container_width=True,
                        hide_index=True
                    )
                else:
                    st.info("No database statistics available.")

            except Exception as e:
                st.error("Unable to load platform analytics.")
                st.exception(e)

            st.divider()
            st.subheader("Recent Admin Logs")

            try:
                logs = list_admin_logs(limit=50)

                if logs:
                    st.dataframe(
                        pd.DataFrame(logs),
                        use_container_width=True,
                        hide_index=True
                    )
                else:
                    st.info("No admin activity logged yet.")

            except Exception as e:
                st.error("Unable to load admin logs.")
                st.exception(e)
