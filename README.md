# 🔎 FindIt Campus

> **Your Campus. One Community.**  
> An intelligent lost-and-found and student community platform built with Python and Streamlit.

---

## 🚀 Quick Deployment Guide

### Option 1: Streamlit Community Cloud (Recommended — 100% Free)

Streamlit Community Cloud is the fastest and official way to deploy Streamlit apps for free with a public URL:

1. **Push this repository to GitHub**:
   ```bash
   git branch -M main
   git remote add origin https://github.com/<your-username>/FindIt-Campus.git
   git push -u origin main
   ```
2. Go to **[share.streamlit.io](https://share.streamlit.io)** and sign in with GitHub.
3. Click **"New app"**.
4. Select your repository: `FindIt-Campus`, branch: `main`, and main file path: `app.py`.
5. Click **"Deploy"**! Your app will be live with a shareable URL within 1-2 minutes.

---

### Option 2: Render (Free Web Service)

1. Create a free account on **[render.com](https://render.com)**.
2. Click **New +** → **Web Service**.
3. Connect your GitHub repository.
4. Set the following settings:
   - **Environment**: `Python 3`
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `streamlit run app.py --server.port $PORT --server.address 0.0.0.0`
5. Click **Create Web Service**.

---

### Option 3: Docker Deployment

You can build and run this container anywhere (AWS, GCP, Railway, or locally):

```bash
# Build the Docker image
docker build -t findit-campus .

# Run the container
docker run -p 8501:8501 findit-campus
```
Access the app at `http://localhost:8501`.

---

## 💻 Local Development

1. Create and activate a virtual environment:
   ```bash
   python -m venv .venv
   # Windows:
   .venv\Scripts\activate
   # macOS/Linux:
   source .venv/bin/activate
   ```
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Run the app:
   ```bash
   streamlit run app.py
   ```

---

## 🛠️ Tech Stack
- **Frontend / Application**: [Streamlit](https://streamlit.io/)
- **Backend / Database**: Python SQLite3
- **Data & Similarity Processing**: Pandas, Scikit-learn
- **Visualization**: Plotly
