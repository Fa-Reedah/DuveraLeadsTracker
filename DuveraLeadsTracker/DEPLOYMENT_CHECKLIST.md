# Deployment checklist

- [ ] Confirm the app works locally and the contact records persist after restart.
- [ ] Choose a host for the FastAPI service and a managed PostgreSQL provider.
- [ ] Create the production database and keep its connection string private.
- [ ] Set `APP_PASSWORD`, `SESSION_SECRET` and `DATABASE_URL` in the host's environment settings.
- [ ] Build the frontend as part of the deployment build command.
- [ ] Confirm the deployed site uses HTTPS.
- [ ] Sign in and add a test contact.
- [ ] Complete a test checklist item and refresh the site to confirm persistence.
- [ ] Export contacts and confirm the CSV is readable.
- [ ] Delete the test contact.
- [ ] Configure a recurring database backup or establish a manual backup routine.
- [ ] Only then begin entering real class representative records.

Do not put `.env`, database credentials or real student contact lists in a public GitHub repository.
