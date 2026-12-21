# Yoto Hub

Put a podcast's **entire history** on Yoto cards, and manage your Yoto players and Make Your Own (MYO) cards from one self-hosted web page.

Podcast cards made the usual way only show the latest handful of episodes. Yoto Hub reads the whole feed, splits it into playlists in your Yoto library, and keeps them up to date. Link each playlist to a blank MYO card once, and new episodes turn up on their own.

> Unofficial. Not affiliated with or endorsed by Yoto. It uses Yoto's public developer API with an app you register yourself.

## What it does

**Podcasts**
- Every episode in the feed, oldest first, on cards of up to 100 episodes, plus an optional "Latest" card.
- Split by episode count, by season (with the season's artwork as the cover), or by your own title rules.
- Cards that would share the same artwork get their name on the cover ("Vol 2", "Latest"), so you can tell them apart when browsing on a player that shows covers (names in unaccented Latin letters only).
- Episodes the publisher later drops from the feed stay on your cards.
- Choose where players get each show's audio: this server, the original source, or uploaded to Yoto. See [Where the audio comes from](#where-the-audio-comes-from).
- Feeds are checked every 6 hours. Cards are updated in place, so linked physical cards keep working.

**Library**: rename, reorder and remove chapters, pick icons or upload your own, add tracks by upload or streaming URL, and manage library groups.

**Players**: battery and what's playing, volume, pause, stop, sleep timer, nightlight, and the player's settings.

## Quick start

1. Register an app at [dashboard.yoto.dev](https://dashboard.yoto.dev) as a public client (no secret). Add `<APP_BASE_URL>/auth/callback` as an allowed callback URL. It has to match exactly.
2. Get the files and fill in `.env`:

   ```sh
   git clone https://github.com/RobertDWhite/yoto-hub.git && cd yoto-hub
   cp .env.example .env
   docker compose up -d
   ```

3. Open `APP_BASE_URL`, go to **Account**, and sign in with Yoto.
4. In **Podcasts**, search for a show or paste a feed URL, and add it.
5. In the Yoto app, link each new playlist to a blank MYO card.

## Configuration

| Variable | Default | What it is |
|---|---|---|
| `YOTO_CLIENT_ID` | none, required | Client ID of your Yoto developer app |
| `APP_BASE_URL` | `http://localhost:8080` | Where you open the UI |
| `PUBLIC_BASE_URL` | `APP_BASE_URL` | Address written into podcast cards. Players must be able to reach it |
| `YOTO_REDIRECT_URI` | `<APP_BASE_URL>/auth/callback` | OAuth callback, if yours differs |
| `SYNC_INTERVAL` | `21600` | Seconds between feed checks |
| `DATA_DIR` | `/data` | Database and saved audio |
| `YOTO_API_URL`, `YOTO_LOGIN_URL`, `YOTO_MQTT_HOST` | Yoto's servers | Only for testing, or if Yoto moves them |

If you change `PUBLIC_BASE_URL` later, sync each podcast (or wait for the next check) so its cards pick up the new address. Keep the old address working until then.

## Exposing it safely

**The UI and API have no login.** Anyone who can open them can control your players and edit your library. Keep them on your home network or VPN, or put an authenticating proxy in front.

To play podcast cards away from home, publish **only** `GET` and `HEAD` requests under `/m/` on a public hostname and set `PUBLIC_BASE_URL` to it. That path serves episodes of the podcasts you've added, at random 12-character addresses, and nothing else. [`deploy/examples/httproute.yaml`](deploy/examples/httproute.yaml) shows the split.

## Kubernetes

`deploy/kubernetes` is a plain Kustomize base: a Deployment, a Service and a PVC. Patch the two URLs for your setup.

```sh
kubectl create namespace yoto-hub
kubectl -n yoto-hub create secret generic yoto-hub --from-literal=YOTO_CLIENT_ID=<your client id>
```

Then use the base from your own `kustomization.yaml`, or point Argo CD at this repository as in [`deploy/examples/argocd-application.yaml`](deploy/examples/argocd-application.yaml). Run a single replica only, because the database is SQLite.

## Where the audio comes from

Set this per podcast, when you add it or later in its settings.

| | Your server | Original source | Yoto |
|---|---|---|---|
| How it works | Players fetch episodes from Yoto Hub | Players fetch the podcast's own link | Episodes are uploaded to your Yoto library once |
| Best for | Long shows; keeping episodes the publisher removes | Trying a show out; publishers with simple links | Shows you play often, bedtime and travel |
| Needs this server to play | Yes | No | No |
| Plays without Wi-Fi | No | No | Yes, once the player has downloaded the card |
| Plays in the Yoto phone app | No | No | Yes |
| If the publisher removes an episode | Keeps playing if you saved a copy | Stops | Keeps playing |
| Card limit | 100 episodes | 100 episodes | 100 episodes or 5 hours |
| Disk space here | Only with saved copies | None | None |

- **Your server** can keep saved copies (recommended) or fetch from the publisher on demand. Saved copies start faster and play even if the publisher's site is down.
- **Original source** depends on the publisher. Many links redirect to long, temporary addresses, and Yoto players can fail on those. If a show won't play, pick another option.
- **Yoto** has limits of its own: 60 minutes or 100 MB per episode, and 5 hours per card. Longer groups are split into parts, and episodes over the limit keep playing from this server. A card changes only once all its episodes are uploaded, and physical cards stay linked to the episodes they started with.

The server is always needed to add new episodes to the cards.

## Splitting a podcast

- **By count**: cards of N episodes, cut from the oldest end, so a new episode only changes the last card.
- **By season**: uses the feed's season tags, or a title prefix like `Autumn: Chapter 1`. Each run gets its own card, such as "Autumn 2025" and "Autumn 2026".
- **By rules**: one `title pattern => card name` per line. Patterns are regular expressions, the first match wins, and `*` matches everything. Names can use `{year}` or `{school_year}` (August to July, like `2025–26`).

  ```
  ^Advent => Advent {year}
  ^Bonus|^Trailer => Extras
  * => Main {school_year}
  ```

The podcast's page previews the cards before you save. Any group over 100 episodes is split into parts.

## How it works

Many publishers serve episodes through tracking redirects that end in long signed URLs, and Yoto players can fail on those. When a show plays from your server, Yoto Hub gives every episode a short, stable address, `PUBLIC_BASE_URL/m/<token>.mp3`, and writes the cards as streaming tracks pointing there. It then serves the saved file or proxies the publisher, with seeking supported in both cases.

Yoto's refresh tokens work once and are replaced on every use. The current one lives in the SQLite database in `DATA_DIR`, along with which card belongs to which podcast. Back that file up: without it you sign in again and your podcasts get new cards.

## Limits

- Yoto allows 100 tracks per MYO card, and 5 hours of uploaded audio.
- Streaming tracks (your server or the original source) play on the players, not in the Yoto phone app.
- Podcasts belong to their publishers. This is for your own household's listening; don't redistribute the audio.

## Development

```sh
pip install -r requirements.txt pytest
python -m pytest
DATA_DIR=./data YOTO_CLIENT_ID=... uvicorn yoto_hub.main:app --reload --port 8080
```

FastAPI, SQLite and a plain-JavaScript page with no build step. API docs are at `/api/docs`.

**Releasing:** push a `v*` tag. Once Actions has published the image, update `newTag` in `deploy/kubernetes/kustomization.yaml` on `main`. Installs that follow `main` update at that point.

## License

[MIT](LICENSE)
