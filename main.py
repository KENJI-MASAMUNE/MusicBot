import os
import discord
from discord.ext import commands
from discord import app_commands
from dotenv import load_dotenv
import yt_dlp # NEW
from collections import deque # NEW
import asyncio # NEW
import urllib.parse

# Environment variables for tokens and other sensitive data
load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")

# Create the structure for queueing songs - Dictionary of queues
SONG_QUEUES = {}

async def search_ytdlp_async(query, ydl_opts):
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, lambda: _extract(query, ydl_opts))

def _extract(query, ydl_opts):
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        return ydl.extract_info(query, download=False)

def extract_video_id(url):
    parsed = urllib.parse.urlparse(url)
    if parsed.netloc in ("www.youtube.com", "youtube.com"):
        if parsed.path == "/watch":
            return urllib.parse.parse_qs(parsed.query).get("v", [None])[0]
    elif parsed.netloc in ("youtu.be",):
        # Extract ID from path (e.g., /NIv6lMoCOGY)
        return parsed.path.strip("/")
    return None


# Setup of intents. Intents are permissions the bot has on the server
intents = discord.Intents.default()
intents.message_content = True

# Bot setup
bot = commands.Bot(command_prefix="!", intents=intents)

# Bot ready-up code
@bot.event
async def on_ready():
    await bot.tree.sync()
    print(f"{bot.user} is online!")

# Skip command
@bot.tree.command(name="skip", description="Skips the current playing song")
async def skip(interaction: discord.Interaction):
    if interaction.guild.voice_client and (interaction.guild.voice_client.is_playing() or interaction.guild.voice_client.is_paused()):
        interaction.guild.voice_client.stop()
        await interaction.response.send_message("Skipped the current song.")
    else:
        await interaction.response.send_message("Not playing anything to skip.")

# Pause command
@bot.tree.command(name="pause", description="Pause the currently playing song.")
async def pause(interaction: discord.Interaction):
    voice_client = interaction.guild.voice_client

    # Check if the bot is in a voice channel
    if voice_client is None:
        return await interaction.response.send_message("I'm not in a voice channel.")

    # Check if something is actually playing
    if not voice_client.is_playing():
        return await interaction.response.send_message("Nothing is currently playing.")
    
    # Pause the track
    voice_client.pause()
    await interaction.response.send_message("Playback paused!")

# Resume command
@bot.tree.command(name="resume", description="Resume the currently paused song.")
async def resume(interaction: discord.Interaction):
    voice_client = interaction.guild.voice_client

    # Check if the bot is in a voice channel
    if voice_client is None:
        return await interaction.response.send_message("I'm not in a voice channel.")

    # Check if it's actually paused
    if not voice_client.is_paused():
        return await interaction.response.send_message("I'm not paused right now.")
    
    # Resume playback
    voice_client.resume()
    await interaction.response.send_message("Playback resumed!")

# Stop command
@bot.tree.command(name="stop", description="Stop playback and clear the queue.")
async def stop(interaction: discord.Interaction):
    voice_client = interaction.guild.voice_client

    # Check if the bot is in a voice channel
    if not voice_client or not voice_client.is_connected():
        return await interaction.response.send_message("I'm not connected to any voice channel.")

    # Clear the guild's queue
    guild_id_str = str(interaction.guild_id)
    if guild_id_str in SONG_QUEUES:
        SONG_QUEUES[guild_id_str].clear()

    # If something is playing or paused, stop it
    if voice_client.is_playing() or voice_client.is_paused():
        voice_client.stop()

    # (Optional) Disconnect from the channel

    await interaction.response.send_message("Stopped playback and disconnected!")
    await voice_client.disconnect()

# Play next song in the queue
async def play_next_song(voice_client, guild_id, channel):
    if SONG_QUEUES[guild_id]:
        audio_url, title, duration = SONG_QUEUES[guild_id].popleft()
        ffmpeg_options = {
            "before_options": "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
            "options": "-vn -c:a libopus -b:a 96k",
        }
        try:
            source = discord.FFmpegOpusAudio(audio_url, **ffmpeg_options)
            voice_client.play(source, after=lambda e: bot.loop.create_task(play_next_song(voice_client, guild_id, channel)))
        except Exception as e:
            await channel.send(f"Error: {e}")
            await play_next_song(voice_client, guild_id, channel)
    else:
        await voice_client.disconnect()

# LIST QUEUE COMMAND
@bot.tree.command(name="list", description="Show the current song queue.")
async def list_queue(interaction: discord.Interaction):
    guild_id = str(interaction.guild.id)
    if guild_id not in SONG_QUEUES or not SONG_QUEUES[guild_id]:
        await interaction.response.send_message("The queue is empty.", ephemeral=True)
        return

    queue = SONG_QUEUES[guild_id]
    queue_list = "\n".join([
        f"{i+1}. **{title}** ({format_duration(duration)})"
        for i, (_, title, duration) in enumerate(queue)
    ])
    await interaction.response.send_message(f"**Current Queue:**\n{queue_list}", ephemeral=True)

# Helper function to format duration
def format_duration(seconds):
    if seconds == 0 or seconds is None:
        return "Unknown"
    secs = int(seconds)
    mins, secs = divmod(secs, 60)
    return f"{mins}:{secs:02d}"


# Helper: Process song (shared logic)
async def process_song(interaction, voice_client, audio_url, title, duration):
    guild_id = str(interaction.guild_id)
    if guild_id not in SONG_QUEUES:
        SONG_QUEUES[guild_id] = deque()
    SONG_QUEUES[guild_id].append((audio_url, title, duration))

    if voice_client.is_playing() or voice_client.is_paused():
        await interaction.followup.send(f"Added to queue: **{title}** ({format_duration(duration)})")
    else:
        await interaction.followup.send(f"Now playing: **{title}** ({format_duration(duration)})")
        await play_next_song(voice_client, guild_id, interaction.channel)

# /play (text search)
@bot.tree.command(name="play", description="Search for a song by name.")
@app_commands.describe(song_query="Song name")
async def play(interaction: discord.Interaction, song_query: str):
    await interaction.response.defer()
    voice_channel = interaction.user.voice.channel
    if not voice_channel:
        await interaction.followup.send("Join a voice channel first!")
        return

    voice_client = interaction.guild.voice_client
    if not voice_client:
        voice_client = await voice_channel.connect()
    elif voice_channel != voice_client.channel:
        await voice_client.move_to(voice_channel)

    ydl_options = {
        "format": "bestaudio[abr<=96]/bestaudio",
        "noplaylist": True,
        "cookiefile": "cookies.txt",
        "extractor_args": {"youtube": {"player_client": "android"}},
    }
    query = f"ytsearch1:{song_query.strip()}"

    try:
        results = await search_ytdlp_async(query, ydl_options)
        tracks = results.get("entries", [])
        if not tracks:
            await interaction.followup.send("No results found.")
            return

        first_track = tracks[0]
        audio_url = first_track["url"]
        title = first_track.get("title", "Untitled")
        duration = first_track.get("duration", 0)

        await process_song(interaction, voice_client, audio_url, title, duration)
    except Exception as e:
        await interaction.followup.send(f"Error: {e}")

# /playurl (URL)
@bot.tree.command(name="playurl", description="Play a song from a YouTube URL.")
@app_commands.describe(url="YouTube URL")
async def playurl(interaction: discord.Interaction, url: str):
    await interaction.response.defer()
    voice_channel = interaction.user.voice.channel
    if not voice_channel:
        await interaction.followup.send("Join a voice channel first!")
        return

    voice_client = interaction.guild.voice_client
    if not voice_client:
        voice_client = await voice_channel.connect()
    elif voice_channel != voice_client.channel:
        await voice_client.move_to(voice_channel)

    video_id = extract_video_id(url)
    if not video_id:
        await interaction.followup.send("Invalid YouTube URL.")
        return

    ydl_options = {
        "format": "bestaudio[abr<=96]/bestaudio",
        "noplaylist": True,
        "cookiefile": "cookies.txt",
        "extractor_args": {
            "youtube": {
                "player_client": "android",  # Try "android", "web", or "mvp"
                "skip_live": True
            }
        },
        "quiet": True,  # Reduce console spam
    }

    query = f"https://www.youtube.com/watch?v={video_id}"

    try:
        results = await search_ytdlp_async(query, ydl_options)
        if not results:
            await interaction.followup.send("No results found.")
            return

        audio_url = results["url"]
        title = results.get("title", "Untitled")
        duration = results.get("duration", 0)

        await process_song(interaction, voice_client, audio_url, title, duration)
    except Exception as e:
        await interaction.followup.send(f"Error: {e}")



# Run the bot
bot.run(TOKEN)