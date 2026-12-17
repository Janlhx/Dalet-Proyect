# Privacy Policy — Dalet Bot

**Last Updated:** December 2026

This Privacy Policy explains how **Dalet** ( the Bot, we, us) collects, uses, stores, and protects user information when you interact with the Bot on Discord.

---

### 1. Information We Collect
To provide core functionality, Dalet collects and processes minimal data:

1. **Discord Identifiers**:
   - **User IDs**: To associate linked osu! accounts, user preferences, and command usage statistics (stored without your ID if you opt out with `/privacy optout`).
   - **Server (Guild) & Channel IDs**: To store channel locks and server settings.
   - **Usernames & Nicknames**: To display scores and user statistics in embeds.

2. **osu! Account Data**:
   - When you link your account using /link, we store your public osu! username and User ID.
   - We query public statistics (PP, rank, accuracy, best scores) directly from the official public osu! API (Bancho).
   - When you look up your own linked account, Dalet may save short osu! milestones (a new top play, a rank or pp mark, a fail close to the end) so she can mention them later. They are kept for at most 60 days, are not saved if you opted out or the server turned memory off, and `/privacy forget` deletes them.
   - **Replay coach (`/coach`)**: the `.osr` file you send is read in memory and discarded; it is never stored or sent to anyone. Only a short set of measured facts (accuracy, misses, UR, timing numbers; no cursor data) is sent to the AI provider (DeepSeek, or Groq as backup) to write Dalet's comment. If the replay is yours (same player name or lazer user ID as your linked osu! account) and you did not opt out, Dalet saves its metrics (map, mods, stars, accuracy, misses, UR, mean error, per-third and per-miss-type counts) in the `OsuReplayAnalyses` table to compare you against yourself later, plus any coach achievement it unlocks. Replays of other players are analyzed but never saved. `/privacy me` counts these analyses and `/privacy forget` deletes them. To verify a coach achievement, Dalet looks up your public scores on that map on osu!.
3. **Inside jokes (per server) and opinions (global)**:
   - When several different people laugh at something Dalet said, she saves a one-line summary of the joke for that server, plus the IDs of the people involved (so they can delete it). It is never shared with other servers.
   - When you ask her opinion about a general topic, her own answer may be saved as her opinion, the same in every server, with your ID as the person who asked. Your words are not saved, and nothing is saved when the question names a person, a role, a channel or something specific to your server.
   - Nothing is saved if you opted out or the server turned memory off. `/privacy forget` deletes every joke you are part of and the opinions formed from your questions; `/moments forget` and `/opinions forget` delete single entries.

4. **Ko-fi supporters (optional)**:
   - If you become a supporter on Ko-fi and connect your Discord there, the Ko-fi bot gives you a role in Dalet's support server. Dalet only checks whether your account has that role and stores your User ID, whether you are an active supporter, and dates (since when, last check). She never receives or stores your email, your Ko-fi name or how much you paid.
   - She thanks you once and, unless you opted out of memory, remembers that you support her. She does not bring it up in public unless you do.
   - `/privacy forget` deletes this record (perks come back at the next check if you still have the role).

5. **Message Context (AI Interactions)**:
   - Dalet keeps a short local log of recent messages in servers where she is present (default 30 days, then deleted automatically) so she can follow the conversation, write `/resumir` summaries, and answer `/lore` searches. Messages that start with a bot command prefix are not logged.
   - When you talk with Dalet, she may save short **memories** about you (for example, your name or things you told her) and a **personality profile** that helps her reply in a consistent way. She may also save **style lessons** drawn from a conversation to improve her replies.
   - When you mention @Dalet or use AI commands, your message and relevant chat history are sent in real time to an AI provider to generate the reply.
   - If you send Dalet an image while talking to her, the image is passed to the AI provider (DeepSeek) so she can read it. Images are not stored by Dalet, and she never reads images in proactive mode.
   - You can turn all of this off for yourself with `/privacy optout`, and server admins can turn it off for their whole server with `/privacy server`.

---

### 2. How We Use Your Information
We use the collected information exclusively to:
- Deliver requested bot commands (e.g., displaying your profile, skills breakdown, or server leaderboard).
- Generate contextual AI responses with Dalet's custom persona.
- Maintain operational stability and diagnose technical errors.

We **NEVER** sell, rent, monetize, or share your personal data with third-party advertising companies.

---

### 3. Data Storage & Security
- Data is stored securely in encrypted databases (Turso Cloud / SQLite).
- Access to production databases is strictly restricted to the bot developer.
- We implement industry-standard safeguards to prevent unauthorized access or disclosure.

---

### 4. Third-Party Services
Dalet integrates with reputable external APIs to fulfill specific features:
- **Discord API**: Core bot gateway and interactions.
- **ppy.sh (osu! API v2)**: Public beatmap and player statistics.
- **AI Inference Providers (DeepSeek, Google Gemini, Groq)**: Stateless API calls to process conversational queries. Message content passed to these APIs is subject to their respective data processing standards and is not used to train public models.

---

### 5. Data Retention & Deletion (Right to be Forgotten)
You have full control over your data:
- **See your data**: `/privacy me` (or `d.privacy`) shows what Dalet stores about you.
- **Delete your data**: `/privacy forget` (or `d.forget`) immediately deletes your logged messages, memories, personality profile and style lessons. You can also choose to unlink your osu! account at the same time.
- **Stop collection**: `/privacy optout` stops message logging and memory for you in every server. `/privacy optin` turns it back on.
- **Server-wide**: admins with *Manage Server* can disable message logging and AI memory for their server with `/privacy server`.
- **Unlinking osu! Account**: `/unlink` at any time.
- **Retention**: logged messages are deleted automatically after 30 days.
- **Anything else**: contact the developer via Discord or GitHub and all records tied to your Discord User ID will be deleted within 48 hours.

---

### 6. Changes to This Policy
We may update this Privacy Policy from time to time. Any significant updates will be noted in the Bot's changelog (d.changelog).

---

### 7. Contact
For any privacy-related inquiries, requests, or questions:
- **Developer / Maintainer**: Litxe
- **Discord**: @Litxe
- **GitHub**: [Dalet-Proyect](https://github.com/Janlhx/Dalet-Proyect)
