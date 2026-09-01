# Cookie-Based Authentication

## Summary

Migrated Google OAuth token storage from `localStorage` to browser cookies for better persistence and to prevent requiring re-authentication on every page load.

## Changes Made

### static/app.js

**Added Cookie Utility Functions:**
```javascript
function setCookie(name, value, days) {
    const expires = new Date();
    expires.setTime(expires.getTime() + days * 24 * 60 * 60 * 1000);
    document.cookie = `${name}=${value};expires=${expires.toUTCString()};path=/;SameSite=Strict`;
}

function getCookie(name) {
    const nameEQ = name + "=";
    const ca = document.cookie.split(';');
    for (let i = 0; i < ca.length; i++) {
        let c = ca[i];
        while (c.charAt(0) === ' ') c = c.substring(1, c.length);
        if (c.indexOf(nameEQ) === 0) return c.substring(nameEQ.length, c.length);
    }
    return null;
}

function deleteCookie(name) {
    document.cookie = `${name}=;expires=Thu, 01 Jan 1970 00:00:00 UTC;path=/;`;
}
```

**Replaced all localStorage calls:**
- ❌ `localStorage.setItem('authToken', authToken)` 
- ✅ `setCookie('authToken', authToken, 30)` - 30 day expiration

- ❌ `localStorage.getItem('authToken')`
- ✅ `getCookie('authToken')`

- ❌ `localStorage.removeItem('authToken')`
- ✅ `deleteCookie('authToken')`

## Benefits

1. **Persistent Sessions**: Cookie persists for 30 days, no need to re-login
2. **Better UX**: Users stay logged in across browser sessions
3. **Security**: Uses `SameSite=Strict` to prevent CSRF attacks
4. **Automatic Cleanup**: Cookie expires after 30 days
5. **Clean State**: Logout properly clears the cookie

## Cookie Settings

- **Name**: `authToken`
- **Expiration**: 30 days from creation
- **Path**: `/` (available site-wide)
- **SameSite**: `Strict` (prevents cross-site requests)
- **Secure**: Not set (would require HTTPS in production)

## Testing

✅ JavaScript syntax validated with Node.js

## Usage Flow

1. **First Login**: User signs in with Google → Token stored in cookie for 30 days
2. **Return Visit**: Cookie automatically loaded → Token verified → User logged in
3. **Logout**: Cookie deleted → User redirected to login screen
4. **Token Expiry**: Invalid token detected → Cookie deleted → Login required

## Production Considerations

For production deployment, consider:

1. **Enable Secure flag** (requires HTTPS):
   ```javascript
   document.cookie = `${name}=${value};expires=${expires.toUTCString()};path=/;SameSite=Strict;Secure`;
   ```

2. **Shorter expiration** for sensitive data (e.g., 7 days instead of 30)

3. **Token refresh mechanism** to extend sessions without re-login

4. **HttpOnly cookies** (would require server-side implementation to prevent JavaScript access)

## Migration Note

Users with existing localStorage tokens will need to re-login once. The cookie will then be set and persist.
