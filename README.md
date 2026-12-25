# GWP alerts

Free email alerts for water outages in Tbilisi and Rustavi, by street.

**Sign up:** https://wateralerts-georgia.github.io/

Unofficial project, not affiliated with Georgian Water and Power (GWP).

## How it works

1. The page prepares an email with the chosen city and street. Sending it signs that address up.
2. About every 30 minutes a GitHub Actions job reads new sign-ups, checks GWP's outage lists and emails everyone whose street is mentioned.
3. Replying `stop` deletes the address.

There is no server. GWP's site only answers requests from Georgia, so the job reads it through [Globalping](https://globalping.io/) probes in Tbilisi. Subscribers are kept on a branch of a separate private repo and never appear in this repo or its logs.

Limits: Gmail sends at most 500 emails a day, one address can follow 10 streets, and alerts can arrive late.

## Run your own copy

1. Copy this repo and create a private repo with a branch `alerts-state` holding `subscribers.json` and `sent.json`, each containing `{}`. Save its `owner/name` here as the secret `STATE_REPO`.
2. Add a deploy key with write access to the private repo and save its private half here as the secret `STATE_DEPLOY_KEY`.
3. Create an environment `every-30-minutes` with a 30-minute wait timer.
4. Copy `.env.example` to `.env`, fill it in and run `gh secret set -f .env`.
5. In Settings → Pages choose GitHub Actions, then run **Publish page** and **Check outages**.

Tests: `python -m unittest`
