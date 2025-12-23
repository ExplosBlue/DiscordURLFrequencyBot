'''
A Discord bot that scrapes messages from all text channels in all guilds it is part of, extracts URLs, counts domain occurrences,
and outputs a list of frequently shared domains as whitelist candidates.
'''

import asyncio
import json
import logging
import os
import re

from collections import Counter
from io import BytesIO
from pathlib import Path
from typing import Iterable, Set

import discord
import tldextract

def setup_logging() -> logging.Logger:
    '''Sets up logging configuration.'''
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%H:%M:%S",
    )
    log = logging.getLogger("link_scraper")
    logging.getLogger("discord.http").setLevel(logging.ERROR)
    return log

def load_config(path: str = "config.json") -> tuple[int, int, Set[int]]:
    '''Loads configuration from a JSON file.'''
    cfg_path = Path(path)
    with cfg_path.open("r", encoding="utf-8") as f:
        cfg = json.load(f)

    target_guild_id = cfg["target_guild_id"]
    result_channel_id = cfg["result_channel_id"]
    ignored_channels = set(cfg.get("ignored_channels", []))
    return target_guild_id, result_channel_id, ignored_channels

class LinkScraperBot(discord.Client):
    '''A Discord bot that scrapes messages to find and count shared domains.'''
    def __init__(self, target_guild_id: int, result_channel_id: int, ignored_channels: Set[int], url_regex: re.Pattern[str], logger: logging.Logger) -> None:
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(intents=intents)

        self.target_guild_id = target_guild_id
        self.result_channel_id = result_channel_id
        self.ignored_channels = ignored_channels
        self.url_regex = url_regex
        self.log = logger

        self.domain_counter: Counter[str] = Counter()
        self.scan_semaphore = asyncio.Semaphore(4)

    def extract_domains(self, text: str) -> Iterable[str]:
        '''Extracts domains from URLs found in the given text.'''
        for match in self.url_regex.findall(text):
            extracted = tldextract.extract(match)
            if extracted.domain and extracted.suffix:
                yield f"{extracted.domain}.{extracted.suffix}"

    def extract_from_message(self, message: discord.Message) -> list[str]:
        '''Extracts all domains from a Discord message, including content, attachments, and embeds.'''
        urls: list[str] = []

        if message.content:
            urls.extend(self.extract_domains(message.content))

        for attachment in message.attachments:
            urls.extend(self.extract_domains(attachment.url))

        for embed in message.embeds:
            if embed.url:
                urls.extend(self.extract_domains(embed.url))
            if embed.description:
                urls.extend(self.extract_domains(embed.description))
            if embed.title:
                urls.extend(self.extract_domains(embed.title))
        return urls

    def build_json_bytes(self, counter: Counter[str]) -> BytesIO:
        '''Builds a JSON BytesIO object from the domain counter.'''
        data = {
            domain: count for domain,
            count in counter.most_common()
        }

        json_bytes = json.dumps(data, indent=2, sort_keys=False).encode("utf-8")

        return BytesIO(json_bytes)

    def save_json_locally(self, counter: Counter[str], filename: str = "domain_list.json") -> None:
        '''Saves the domain counter as a JSON file locally.'''
        data = {
            domain: count for domain,
            count in counter.most_common()
        }
        with open(filename, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, sort_keys=False)
        self.log.info("Saved domain list locally to %s", filename)

    async def scan_channel(self, channel: discord.TextChannel) -> None:
        '''Scans a single text channel for messages and counts domains.'''
        async with self.scan_semaphore:
            url_count = 0
            message_count = 0
            async for message in channel.history(oldest_first=True, limit=None):
                found_urls = self.extract_from_message(message)
                self.domain_counter.update(found_urls)

                message_count += 1
                url_count += len(found_urls)

                if message_count % 500 == 0:
                    self.log.info("    #%s: %d messages processed", channel.name, message_count)

            self.log.info("  Finished #%s (%d messages, %d URLs)", channel.name, message_count, url_count)

    async def send_results(self) -> None:
        '''Sends the domain whitelist results to a specified channel.'''

        self.save_json_locally(self.domain_counter)

        guild = self.get_guild(self.target_guild_id)
        if guild is None:
            self.log.error("Result guild not found")
            return

        channel = guild.get_channel(self.result_channel_id)
        if channel is None:
            self.log.error("Result channel not found")
            return

        file_obj = self.build_json_bytes(self.domain_counter)

        discord_file = discord.File(fp=file_obj, filename="domain_list.json")

        await channel.send(content="Domain list generated from link scrape:", file=discord_file)

    async def on_ready(self) -> None:
        '''Called when the bot is ready. Scrapes messages and counts domains.'''
        self.log.info("Logged in as %s", self.user)

        tasks: list[asyncio.Task[None]] = []

        guild = self.get_guild(self.target_guild_id)
        if guild is None:
            self.log.error("Result guild not found")
            return

        self.log.info("Guild: %s (%d channels)", guild.name, len(guild.text_channels))

        for channel in guild.text_channels:
            if channel.id in self.ignored_channels:
                self.log.info("  Skipping #%s (ignored)", channel.name)
                continue

            if not channel.permissions_for(guild.me).read_message_history:
                self.log.info("  Skipping #%s (no history access)", channel.name)
                continue

            task = asyncio.create_task(self.scan_channel(channel))
            tasks.append(task)

        self.log.info("Starting scrape of %d channels...", len(tasks))
        await asyncio.gather(*tasks)

        self.log.info("Scrape complete: %d unique domains found", len(self.domain_counter))

        await self.send_results()
        await self.close()

def main() -> None:
    '''Main entry point for the bot.'''
    log = setup_logging()
    target_guild, result_channel, ignored_channels = load_config()
    url_regex = re.compile(r"https?://[^\s]+")

    token = os.getenv("DISCORD_TOKEN")
    if not token:
        log.error("DISCORD_TOKEN environment variable not set")
        exit(1)

    client = LinkScraperBot(
        target_guild_id=target_guild,
        result_channel_id=result_channel,
        ignored_channels=ignored_channels,
        url_regex=url_regex,
        logger=log,
    )
    client.run(token)

if __name__ == "__main__":
    main()
