import io
import logging
import math
from urllib.parse import quote

import discord
from discord import app_commands
from discord.ext import commands
from pymysql import MySQLError

from core.antispam import rate_limit_check
from core.settings import SettingsManager
from database import Database
from util.board import buildTimeTrialProfile, build_board, get_player_avatar
from util.embeds import ErrorEmbed, TextTableEmbed
from util.formatting import formatTime
from util.mappings import TIME_TRIALS, TIME_TRIAL_MEDALS, UI_EMOJI_MAP, getMaxCharacters
from util.requests import request
from util.uuid import detect_uuid_or_name


def getBestMount(mapdata, ranks):
    groups = {"horse": set(), "wyvern": set(), "adasaur": set()}
    names = set()
    if not isinstance(mapdata, list) or not mapdata:
        logging.warning("Wynn api error (map)")
        return None, "Wynn api error (map)", names
    for trial in mapdata:
        if (
            not isinstance(trial, dict)
            or not isinstance(trial.get("name"), str) or not trial["name"]
            or not isinstance(trial.get("mounts"), list)
            or not trial["mounts"]
            or not all(isinstance(mount, str) for mount in trial["mounts"])
            or not any(mount in groups for mount in trial["mounts"])
            or trial["name"] in names
        ):
            logging.warning("wynn api error")
            return None, "wynn api error", set()
        names.add(trial["name"])
        for mount in trial["mounts"]:
            if mount in groups:
                groups[mount].add(trial["name"])
    if not set(TIME_TRIALS).issubset(names) or not all(groups.values()):
        logging.warning("Wynn api error (map2)")
        return None, "Wynn api error (map2)", names
    averages = [
        (sum(ranks[name] for name in courses) / len(courses), mount)
        for mount, courses in groups.items()
        if courses.issubset(ranks)
    ]
    if not averages:
        return None, "No mount fully ranked", names
    average = min(value for value, _ in averages)
    best = [mount for value, mount in sorted(averages) if value == average]
    return (best, average), "", names


class TimeTrialProfileView(discord.ui.View):
    def __init__(self, userid, images):
        super().__init__(timeout=180)
        self.userid = userid
        self.images = images
        self.page = 0

    async def interaction_check(self, interaction):
        if interaction.user.id != self.userid:
            await interaction.response.send_message("Only the person who requested this profile can change its panel.", ephemeral=True)
            return False
        return True

    @discord.ui.button(emoji="🏁", label="Trial details", style=discord.ButtonStyle.secondary)
    async def togglePanel(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page = 1 - self.page
        button.label = "Overview" if self.page else "Trial details"
        await interaction.response.edit_message(
            attachments=[discord.File(io.BytesIO(self.images[self.page]), filename="tt_profile.png")],
            view=self,
        )

class TimeTrialLeaderboardView(discord.ui.View):
    def __init__(self, userid, trial, count):
        super().__init__(timeout=180)
        self.userid = userid
        self.trial = trial
        self.count = min(count, 100)
        self.page = 0
        self.isfancy = SettingsManager("user", userid).get("preferred_leaderboard_output_type") == "image"

    async def interaction_check(self, interaction):
        if interaction.user.id != self.userid:
            await interaction.response.send_message("Only command user can flip pages", ephemeral=True)
            return False
        return True

    async def getPage(self):
        if self.trial.casefold() == "overall":
            rows = await Database.fetch(
                "SELECT p.uuid, n.name, p.total_time, "
                "(SELECT COUNT(*) + 1 FROM time_trial_totals faster "
                "WHERE faster.trial_count = p.trial_count AND faster.total_time < p.total_time) AS ranking "
                "FROM time_trial_totals p LEFT JOIN uuid_name n ON n.uuid = p.uuid "
                "WHERE p.trial_count = %s "
                "ORDER BY p.total_time, p.uuid LIMIT %s OFFSET %s",
                (len(TIME_TRIALS), 10, self.page * 10),
            )
        else:
            rows = await Database.fetch(
                "SELECT p.uuid, n.name, p.best_time, p.medals, "
                "(SELECT COUNT(*) + 1 FROM time_trial_records faster "
                "WHERE faster.trial_name = p.trial_name AND faster.best_time < p.best_time) AS ranking "
                "FROM time_trial_records p LEFT JOIN uuid_name n ON n.uuid = p.uuid "
                "WHERE p.trial_name = %s ORDER BY p.best_time, p.uuid LIMIT %s OFFSET %s",
                (self.trial, 10, self.page * 10),
            )
        if rows is None:
            raise RuntimeError("Could not retrieve timetrial leaderboard")
        if self.trial.casefold() == "overall":
            values = [[f"#{row['ranking']}", row["name"] or row["uuid"], formatTime(row["total_time"])] for row in rows]
            headers = ["Rank", "Player", "Total Time"]
        else:
            values = [
                [f"#{row['ranking']}", row["name"] or row["uuid"], formatTime(row["best_time"]), TIME_TRIAL_MEDALS.get(row["medals"], "?")]
                for row in rows
            ]
            headers = ["Rank", "Player", "Time", "Medal"]
        pages = max(1, math.ceil(self.count / 10))
        footer = f"Tracked players only{f' | All {len(TIME_TRIALS)} trials required' if self.trial.casefold() == 'overall' else ''} | Page {self.page + 1}/{pages}"
        if self.isfancy:
            board = await build_board(
                [value[1:] for value in values], 0,
                value_headers=headers[2:], rank_values=[row["ranking"] for row in rows],
            )
            return {"content": None, "embed": None, "attachments": [board]}
        embed = TextTableEmbed(
            headers, values,
            title=f"{self.trial} - Time Trial",
            footer=footer,
            color=0x333333,
        )
        return {"content": None, "embed": embed, "attachments": []}

    async def updatePage(self, interaction):
        await interaction.response.defer()
        try:
            message = await self.getPage()
        except (MySQLError, RuntimeError):
            logging.exception("Couldn't load the leaderboard page")
            return await interaction.followup.send(embed=ErrorEmbed("Couldn;t load the leaderboard"), ephemeral=True)
        await interaction.edit_original_response(**message, view=self)

    @discord.ui.button(emoji=UI_EMOJI_MAP["left_arrow"], row=1)
    async def previousPage(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.page == 0:
            return await interaction.response.send_message("You are already at the first page", ephemeral=True)
        self.page -= 1
        await self.updatePage(interaction)

    @discord.ui.button(emoji=UI_EMOJI_MAP["right_arrow"], row=1)
    async def nextPage(self, interaction: discord.Interaction, button: discord.ui.Button):
        if (self.page + 1) * 10 >= self.count:
            return await interaction.response.send_message("You are at the last page.", ephemeral=True)
        self.page += 1
        await self.updatePage(interaction)

    @discord.ui.button(emoji=UI_EMOJI_MAP.get("newspaper", "📰"), row=1)
    async def toggleTableView(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.isfancy = not self.isfancy
        await self.updatePage(interaction)

class TimeTrial(commands.GroupCog, name="timetrial"):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="leaderboard", description="See the fastest players for a time trial")
    @app_commands.describe(trial="Time trial or overall rankings")
    @rate_limit_check()
    async def leaderboard(self, interaction: discord.Interaction, trial: str):
        await interaction.response.defer()
        try:
            if trial.casefold() == "overall":
                count = await Database.fetchrow(
                    "SELECT COUNT(*) AS total FROM time_trial_totals WHERE trial_count = %s",
                    (len(TIME_TRIALS),),
                )
            else:
                count = await Database.fetchrow(
                    "SELECT COUNT(*) AS total FROM time_trial_records WHERE trial_name = %s", (trial,)
                )
            view = TimeTrialLeaderboardView(interaction.user.id, trial, count["total"])
            message = await view.getPage()
        except (MySQLError, RuntimeError):
            logging.exception("Couldn't load time trial leaderboard")
            return await interaction.followup.send(embed=ErrorEmbed("Couldn't load the time trial leaderboard."))
        attachments = message.pop("attachments")
        await interaction.followup.send(**message, files=attachments, view=view)

    @leaderboard.autocomplete("trial")
    async def trialAutocomplete(self, interaction: discord.Interaction, current: str):
        return [
            app_commands.Choice(name=name, value=name)
            for name in ("Overall", *TIME_TRIALS) if current.casefold() in name.casefold()
        ][:25]

    @app_commands.command(name="profile", description="View a player's account-wide time trial profile")
    @app_commands.describe(name="Player username or UUID")
    @rate_limit_check()
    async def profile(self, interaction: discord.Interaction, name: str):
        await interaction.response.defer()
        if detect_uuid_or_name(name) == "invalid":
            return await interaction.followup.send(embed=ErrorEmbed("Invalid username or UUID."))
        data = await request(
            f"https://api.wynncraft.com/v3/player/{quote(name, safe='')}?fullResult",
            use_wynn_auth=True,
        )
        if not isinstance(data, dict) or not data.get("uuid") or not data.get("username"):
            return await interaction.followup.send(embed=ErrorEmbed("Couldnt fetch that player's Wynncraft profile."))
        globaldata = data.get("globalData")
        trialdata = globaldata.get("timeTrials") if isinstance(globaldata, dict) else None
        if not isinstance(trialdata, dict) or not isinstance(trialdata.get("list"), dict):
            return await interaction.followup.send(embed=ErrorEmbed("time trial data is api hidden!!"))
        trials = trialdata["list"]
        if any(
            not isinstance(result, dict)
            or type(result.get("bestTime")) is not int or result["bestTime"] <= 0
            or type(result.get("medals")) is not int or result["medals"] not in TIME_TRIAL_MEDALS
            for result in trials.values()
        ):
            logging.error("Invalid time trial data for %s", data["uuid"])
            return await interaction.followup.send(embed=ErrorEmbed("Wynncraft api error"))
        try:
            rows = await Database.fetch(
                "SELECT p.trial_name, p.best_time, "
                "(SELECT COUNT(*) + 1 FROM time_trial_records faster "
                "WHERE faster.trial_name = p.trial_name AND faster.best_time < p.best_time) AS ranking "
                "FROM time_trial_records p WHERE p.uuid = %s",
                (data["uuid"],),
            )
            if rows is None:
                raise RuntimeError("Couldn't retrieve time trial rankings")
            overall = await Database.fetchrow(
                "SELECT p.total_time, "
                "(SELECT COUNT(*) + 1 FROM time_trial_totals faster "
                "WHERE faster.trial_count = p.trial_count AND faster.total_time < p.total_time) AS ranking "
                "FROM time_trial_totals p WHERE p.uuid = %s AND p.trial_count = %s",
                (data["uuid"], len(TIME_TRIALS)),
            )
        except (MySQLError, RuntimeError):
            logging.exception("Couldnt load time trial profile rankings")
            return await interaction.followup.send(embed=ErrorEmbed("Couldn't load time trial rankings."))
        ranks = {
            row["trial_name"]: row["ranking"]
            for row in rows
            if row["trial_name"] in trials and row["best_time"] == trials[row["trial_name"]]["bestTime"]
        }
        complete = set(trials) == set(TIME_TRIALS)
        tracked = complete and set(TIME_TRIALS).issubset(ranks) and overall is not None
        aggregate = overall["total_time"] if tracked else None
        overallrank = overall["ranking"] if tracked else None
        characters = data.get("characters")
        restrictions = data.get("restrictions") or {}
        completion = None
        if isinstance(characters, dict) and isinstance(restrictions, dict) and not restrictions.get("characterDataAccess"):
            charactertrials = []
            for character in characters.values():
                if not isinstance(character, dict):
                    break
                characterdata = character.get("timeTrials", {})
                if not isinstance(characterdata, dict) or not isinstance(characterdata.get("list", {}), dict):
                    break
                charactertrials.append(len(characterdata.get("list", {})))
            else:
                completion = (sum(charactertrials), getMaxCharacters(data.get("supportRank"), characters) * len(TIME_TRIALS))
        mapdata = await request("https://api.wynncraft.com/v3/map/time-trials", use_wynn_auth=True)
        bestmount, mountstatus, mapnames = getBestMount(mapdata, ranks)
        avatar = await get_player_avatar(data["username"], data["uuid"])
        images = buildTimeTrialProfile(
            data["username"], avatar, trials, ranks, aggregate, overallrank,
            complete, completion, bestmount, mountstatus, mapnames,
        )
        view = TimeTrialProfileView(interaction.user.id, images)
        await interaction.followup.send(
            file=discord.File(io.BytesIO(images[0]), filename="tt_profile.png"),
            view=view,
        )


async def setup(bot: commands.Bot):
    await bot.add_cog(TimeTrial(bot))
