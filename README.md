# Discord Link Scraper
A discord bot that generates a frequency list of all domains found in messages for a given server

## Setup

Ensure that a valid `DISCORD_TOKEN` environment variable is set before running the bot.

Create a `config.json` with the following structure to configure the bot:

```json
{
    "target_guild_id": <GuildID>,
    "result_channel_id": <ChannelID>,
    "ignored_channels": [
        <ChannelID>,
        <ChannelID>,
    ]
}
```
