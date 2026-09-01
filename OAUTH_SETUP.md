# Google OAuth Setup Instructions

## Overview
Your jpyvocab app now requires Google OAuth authentication and only allows access to **thebunanna@gmail.com**.

## Setup Steps

### 1. Create Google Cloud Project & OAuth Credentials

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a new project or select an existing one
3. Enable the **Google+ API** (or Identity Platform)
4. Go to **APIs & Services** > **Credentials**
5. Click **Create Credentials** > **OAuth 2.0 Client ID**
6. Configure the OAuth consent screen if prompted:
   - User Type: External (unless you have a Workspace)
   - App name: jpyvocab
   - User support email: thebunanna@gmail.com
   - Authorized domains: (your domain if using one)
   - Developer contact: thebunanna@gmail.com
7. Create OAuth Client ID:
   - Application type: **Web application**
   - Name: jpyvocab Web Client
   - Authorized JavaScript origins:
     - `http://localhost:5000`
     - `http://127.0.0.1:5000`
     - (Add your production domain if deploying)
   - Authorized redirect URIs:
     - `http://localhost:5000`
     - (Add your production domain if deploying)
8. Copy the **Client ID** (looks like: `123456789-abcdef.apps.googleusercontent.com`)

### 2. Update Your Code

Edit `templates/index.html` and replace the placeholder:

```html
<div id="g_id_onload"
     data-client_id="YOUR_GOOGLE_CLIENT_ID_HERE"
     ...
```

With your actual Client ID:

```html
<div id="g_id_onload"
     data-client_id="123456789-abcdef.apps.googleusercontent.com"
     ...
```

### 3. Test Locally

1. Start the Flask server:
   ```bash
   python app.py
   ```

2. Open browser to `http://localhost:5000`

3. You should see a Google Sign-In button

4. Click it and sign in with **thebunanna@gmail.com**

5. If successful, you'll see the jpyvocab interface

6. Any other email will be rejected with "Access denied"

## Security Notes

- The app only accepts tokens for `thebunanna@gmail.com`
- All API endpoints (`/api/*`) require valid authentication
- Tokens are verified server-side using Google's verification library
- Unauthorized requests return 401/403 errors
- The token is stored in localStorage and sent with all API requests

## Deployment Considerations

When deploying to production:

1. Update the OAuth Client ID authorized origins/redirects with your production domain
2. Consider using environment variables for the allowed email:
   ```python
   ALLOWED_EMAIL = os.environ.get("ALLOWED_EMAIL", "thebunanna@gmail.com")
   ```
3. Use HTTPS in production (required by Google OAuth)
4. Consider adding rate limiting to prevent token verification abuse

## Troubleshooting

**"Access denied" error:**
- Make sure you're signing in with thebunanna@gmail.com
- Check the server logs for the email that was detected

**"Invalid token" error:**
- Check that your Client ID is correctly configured
- Ensure authorized origins match your URL exactly
- Check browser console for errors

**Google Sign-In button doesn't appear:**
- Check browser console for JavaScript errors
- Verify the Google Identity Services script is loading
- Clear browser cache and reload

**Server returns 401 on all requests:**
- Token may have expired - click Logout and sign in again
- Check that the Authorization header is being sent (browser devtools > Network)
