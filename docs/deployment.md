# Going live

Settings come from environment variables or the project's `.env` file. Before you deploy:

1. Create a secret key:

    ```bash
    python -c "from django.core.management.utils import get_random_secret_key as k; print(k())"
    ```

2. Set these values:

    ```bash
    DJANGO_DEBUG=false
    DJANGO_SECRET_KEY='the key from step 1'
    DJANGO_ALLOWED_HOSTS=example.com
    CSRF_TRUSTED_ORIGINS=https://example.com
    FRONTEND_URL=https://app.example.com
    ```

    With debug off, the project refuses to start with the development key.

3. Set up the database, email and, if you use them, Redis and CORS variables listed in
   `.env.example`.

4. Prepare and check the project:

    ```bash
    python manage.py migrate
    python manage.py collectstatic
    python manage.py check --deploy
    ```

    `check --deploy` lists HTTPS settings, such as secure cookies and HSTS, that depend on
    your server.

5. Run it with a WSGI server such as Gunicorn, which you install yourself:

    ```bash
    gunicorn config.wsgi
    ```

Your web server has to serve `/static/` from `staticfiles/` and `/media/` from `media/`.
Point health checks at `/api/health/`: it answers 200, or 503 when the database is down.
