# Turns "this person just logged in" into the users.id their tasks belong to.
# Plain Python with no AI parts, like tasks.py.
#
# The login provider (Cognito) gives us two things about the person:
#   sub   - its permanent id for them. It never changes, so it's what we match on.
#   email - can change, so it's only used the very first time, to link a login
#           to a user that setup_db.py created before logins existed (OWNER_EMAIL).

from sqlalchemy import text


class LoginError(Exception):
    # A login we refuse. The message is safe to show to the person.
    pass


def get_or_create_user(engine, sub, email, email_verified):
    # Gives back the users.id for this login, creating the user on their first login.
    if not sub:
        raise LoginError("The login didn't say who you are. Please log in again.")

    # Only trust an email the provider has checked. Otherwise anyone could
    # sign up with someone else's email and be linked to that person's tasks.
    if email_verified not in (True, "true"):
        raise LoginError("Please verify your email address first, then log in again.")
    email = email.strip().lower()

    with engine.begin() as conn:
        # 1. Someone we know: they've logged in before
        user_id = conn.execute(
            text("SELECT id FROM users WHERE cognito_sub = :sub"), {"sub": sub}
        ).scalar()
        if user_id is not None:
            return user_id

        # 2. First login for a user who already exists without a login (the owner
        #    from setup_db.py): link this login to them. "cognito_sub IS NULL" makes
        #    sure we never take over a user that's already linked to another login.
        user_id = conn.execute(
            text("""
                UPDATE users SET cognito_sub = :sub
                WHERE email = :email AND cognito_sub IS NULL
                RETURNING id
            """),
            {"sub": sub, "email": email},
        ).scalar()
        if user_id is not None:
            return user_id

        # 3. The email belongs to a user linked to a different login, e.g. an account
        #    that was deleted in Cognito and signed up again. We don't guess: refuse.
        taken = conn.execute(
            text("SELECT 1 FROM users WHERE email = :email"), {"email": email}
        ).scalar()
        if taken:
            raise LoginError("This email is already linked to another login. Please contact the admin.")

        # 4. Someone new
        return conn.execute(
            text("INSERT INTO users (cognito_sub, email) VALUES (:sub, :email) RETURNING id"),
            {"sub": sub, "email": email},
        ).scalar()
