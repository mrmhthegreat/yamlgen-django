# Accounts and login

```yaml
auth:
  enabled: true
  user_model: User                  # a model in this file
  login_by: email                   # email | username | email_or_username
  registration:
    enabled: true
    extra_fields: [name, phone]
  email_verification: mandatory     # mandatory | optional | none
  password_validation:
    min_length: 8
    require_uppercase: true
    require_lowercase: true
    require_number: true
    require_special: false
  groups: [editor]
  jwt:
    access_token_minutes: 30
    refresh_token_days: 7
    rotate_refresh: true
    blacklist: true
```

The user model gets `email` or `username`, `is_active`, `is_staff` and `date_joined`
automatically; you only list your own fields. With `email_or_username`, allauth login
accepts both, while the token endpoint and the HTML login page use the email.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/auth/token/` | Log in and get an access and a refresh token |
| POST | `/api/auth/token/refresh/` | Get a new access token |
| POST | `/api/auth/token/verify/` | Check a token |
| POST | `/api/auth/token/blacklist/` | Log out |
| GET, PATCH | `/api/auth/me/` | Own profile |
| | `/api/auth/browser/v1/...`, `/api/auth/app/v1/...` | Signup, login, email verification, password reset |

The last row is [allauth headless](https://docs.allauth.org/en/latest/headless/index.html):
`browser` for web apps with cookies, `app` for mobile apps. For example:

```bash
curl -X POST http://localhost:8000/api/auth/app/v1/auth/signup \
  -H "Content-Type: application/json" \
  -d '{"email": "ada@example.com", "password": "Fine-Passw0rd", "name": "Ada"}'
```

With mandatory verification this answers 401 with a pending `verify_email` step, and the
token endpoint refuses the account until the address is confirmed. Links in emails point at
`FRONTEND_URL`; your frontend completes them.

## Roles

There are two ways to use `role:<name>` permissions:

- **An enum field named `role`** on the user model. Each user has one role, which users can
  see but not change.
- **`auth.groups`**, when there is no such field. The groups are created on `migrate` and a
  user can be in several.

Assign either in the admin. A new superuser gets the default role like anyone else.

## Social login

```yaml
auth:
  social:
    google: {client_id_env: GOOGLE_CLIENT_ID, secret_env: GOOGLE_CLIENT_SECRET}
    github: ~     # uses GITHUB_CLIENT_ID and GITHUB_SECRET
```

Names follow allauth, for example `linkedin_oauth2` and `twitter_oauth2`.
