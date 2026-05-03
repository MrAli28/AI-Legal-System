# Render Deployment Guide

## Deploy to Render

### Quick Deploy
1. Push this repository to GitHub
2. Go to [render.com](https://render.com)
3. Click "New +" → "Web Service"
4. Connect your GitHub repository
5. Select this repository
6. Render will auto-detect `render.yaml` configuration

### Environment Variables
Set these in Render Dashboard:
- `PORT` = 5510
- `LOCAL_ONLY` = true (to run without Groq API)
- `GROQ_API_KEY` = (optional) Your Groq API key for AI features

### Free Tier Notes
- Render free tier services spin down after 15 minutes of inactivity
- For production, upgrade to paid plan
- First deploy may take 2-3 minutes

### Manual Deployment Steps
```bash
# 1. Push to GitHub
git push origin main

# 2. On Render Dashboard
# - Create new Web Service
# - Connect GitHub
# - Select your repo and branch
# - Environment variables will be pre-filled from render.yaml
# - Deploy!
```

### Health Check
After deployment, visit:
```
https://your-app-name.onrender.com/
```

You should see the AI Legal Companion UI!

## Local Development
```bash
python server.py
# Visit http://localhost:5510/
```

## Notes
- Application runs in LOCAL_ONLY mode by default (uses local documents)
- Add `.env` file locally for secrets (never commit to git)
- Render will install dependencies from `requirements.txt`
