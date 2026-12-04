import re

import discord
from discord import app_commands
from discord.ext import commands

from core.antispam import rate_limit_check
from util.embeds import ErrorEmbed
from util.mappings import EMOJI_MAP, ITEM_TO_EMOJI_MAP, ASPECT_TO_EMOJI_MAP, WARD_TO_EMOJI_MAP
from util.requests import request, request_with_csrf


class Pools(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    LOOT_POOL_NAME_MAP = {
        "silent_expanse": "Silent Expanse",
        "canyon_north": "Canyon of the Lost (North)",
        "canyon_south": "Canyon of the Lost (South)",
        "corkus": "Corkus",
        "sky_islands": "Sky Islands",
        "molten_heights": "Molten Heights",
        "fruma_east": "Fruma East",
        "fruma_west": "Fruma West"
    }

    LOOT_POOL_API_MAP = {
        "silent_expanse": "SE",
        "canyon_north": "NCotlCamp1",
        "canyon_south": "SCotlCamp1",
        "corkus": "Corkus",
        "sky_islands": "Sky",
        "molten_heights": "Molten",
        "fruma_east": "FrumaEast",
        "fruma_west": "FrumaWest"
    }

    ASPECT_POOL_NAME_MAP = {
        "tna": "The Nameless Anomaly",
        "tcc": "The Canyon Colossus",
        "nol": "Nexus of Light",
        "notg": "Nest of The Grootslangs",
        "twp": "The Wartorn Palace"
    }

    ASPECT_POOL_API_MAP = {
        "tna": "TNA",
        "tcc": "TCC",
        "nol": "NOL",
        "notg": "NOG",
        "twp": "TWP"
    }

    BASE_URL = "https://nori.fish"
    TOKEN_URL = f"{BASE_URL}/api/tokens"
    LOOTPOOL_URL = f"{BASE_URL}/api/lootpool"
    CAMPS_URL = "https://api.wynncraft.com/v3/map/camps"
    ASPECTPOOL_URL = f"{BASE_URL}/api/aspects"
    LOOTRUN_ICON_URL = "https://static.wikia.nocookie.net/wynncraft_gamepedia_en/images/f/f0/LootrunUpdateIcon.png/revision/latest"
    ASPECT_ICON_URL = "https://nori.fish/resources/aspect.gif"



    async def buildCanyonPools(self):
        camps = await request(self.CAMPS_URL, use_wynn_auth=True)
        if not isinstance(camps, list):
            return {}

        pools = {}
        for camp in camps:
            if not isinstance(camp, dict) or camp.get("internalName") not in ("NCotlCamp1", "SCotlCamp1"):
                continue
            if not isinstance(camp.get("rewards"), list):
                continue

            pool = {rarity: [] for rarity in ("Mythic", "Fabled", "Legendary", "Rare", "Unique", "Misc")}
            shiny = None
            for reward in camp["rewards"]:
                name = re.sub(r"\u00a7[0-9a-fk-or]", "", reward["name"], flags=re.IGNORECASE)
                if reward.get("shiny"):
                    shiny = {"Item": name}
                elif reward.get("type") == "WARD" or name.startswith("CORKIAN "):
                    pool["Mythic"].append(name.title() if name.startswith("CORKIAN ") else name)
                else:
                    rarity = reward.get("tier", "").title()
                    pool[rarity if rarity in pool else "Misc"].append(name)
            if shiny:
                pool["Shiny"] = shiny
            pools[camp["internalName"]] = pool
        return pools

    async def build_loot_embed(self, pool_key: str | None = None) -> discord.Embed | ErrorEmbed:
        iscanyon = pool_key in ("canyon_north", "canyon_south")
        data = {}
        if pool_key is None or not iscanyon or pool_key == "canyon_south":
            response = await request_with_csrf(self.TOKEN_URL, self.LOOTPOOL_URL)
            if not isinstance(response, dict) or not isinstance(response.get("Loot"), dict) or not response["Loot"]:
                if not iscanyon:
                    return ErrorEmbed("Loot pool data is unavailabel")
            else:
                data.update(response["Loot"])
        if pool_key is None or iscanyon:
            data.update(await self.buildCanyonPools())
            south = data.get("SCotlCamp1", {}).get("Shiny")
            oldshiny = data.get("Canyon", {}).get("Shiny")
            if south and oldshiny and south["Item"] == oldshiny.get("Item") and oldshiny.get("Tracker"):
                south["Tracker"] = oldshiny["Tracker"]

        if pool_key is None:
            embed = discord.Embed(
                title="Loot Pool Overview",
                color=discord.Colour.from_rgb(74, 86, 219)
            )

            for key, name in self.LOOT_POOL_NAME_MAP.items():
                api_name = self.LOOT_POOL_API_MAP[key]
                pool = data.get(api_name)
                if not pool:
                    if key in ("canyon_north", "canyon_south"):
                        embed.add_field(name=f"{name} Mythics", value="Loot pool data unavailable.", inline=False)
                    continue

                field = ""
                shiny = pool.get("Shiny")
                mythics = pool.get("Mythic", [])

                if shiny:
                    icon = EMOJI_MAP.get(ITEM_TO_EMOJI_MAP.get(shiny['Item']), "")
                    tracker = f" (Tracker: {shiny['Tracker']})" if shiny.get("Tracker") else ""
                    field += f"- {EMOJI_MAP['shiny']}{icon} **Shiny** {shiny['Item']}{tracker}\n"

                for item in mythics:
                    emoji_id = ITEM_TO_EMOJI_MAP.get(item) or WARD_TO_EMOJI_MAP.get(item) or ""
                    icon = EMOJI_MAP.get(emoji_id, "")
                    field += f"- {icon} {item}\n"

                embed.add_field(name=f"{name} Mythics", value=field or "None", inline=False)

            embed.set_thumbnail(url=self.LOOTRUN_ICON_URL)
            return embed

        api_name = self.LOOT_POOL_API_MAP[pool_key]
        pool = data.get(api_name)
        if not pool:
            return ErrorEmbed(f"Loot pool data for {api_name} not found.")

        embed = discord.Embed(
            title=f"Loot Pool: {self.LOOT_POOL_NAME_MAP[pool_key] if iscanyon else api_name}",
            color=discord.Colour.from_rgb(74, 86, 219)
        )

        shiny = pool.pop("Shiny", None)
        mythics = pool.pop("Mythic", [])

        text = ""
        if shiny:
            icon = EMOJI_MAP.get(ITEM_TO_EMOJI_MAP.get(shiny['Item']), "")
            tracker = f" (Tracker: {shiny['Tracker']})" if shiny.get("Tracker") else ""
            text += f"- {EMOJI_MAP['shiny']}{icon} **Shiny** {shiny['Item']}{tracker}\n"
        for item in mythics:
            emoji_id = ITEM_TO_EMOJI_MAP.get(item) or WARD_TO_EMOJI_MAP.get(item) or ""
            icon = EMOJI_MAP.get(emoji_id, "")
            text += f"- {icon} {item}\n"
        embed.add_field(name="Mythics", value=text or "None", inline=False)

        for rarity, items in pool.items():
            field = "\n".join(f"- {item}" for item in items)
            embed.add_field(name=rarity, value=field or "None", inline=False)

        embed.set_thumbnail(url=self.LOOTRUN_ICON_URL)
        return embed


    class LootPoolSelect(discord.ui.Select):
        def __init__(self, cog: "Pools"):
            self.cog = cog
            options = [
                discord.SelectOption(label=name, value=key)
                for key, name in cog.LOOT_POOL_NAME_MAP.items()
            ]
            super().__init__(placeholder="Choose a loot pool...", options=options)

        async def callback(self, interaction: discord.Interaction):
            embed = await self.cog.build_loot_embed(self.values[0])
            await interaction.response.edit_message(embed=embed, view=self.view)


    class LootPoolView(discord.ui.View):
        def __init__(self, cog: "Pools"):
            super().__init__()
            self.add_item(Pools.LootPoolSelect(cog))


    @app_commands.command(name="lootpool", description="View the current loot pool for lootrun camps")
    @rate_limit_check()
    async def lootpool(self, interaction: discord.Interaction):
        embed = await self.build_loot_embed()
        view = self.LootPoolView(self)
        await interaction.response.send_message(embed=embed, view=view)


    async def build_aspect_embed(self, raid_key: str | None = None) -> discord.Embed | ErrorEmbed:
        data = await request_with_csrf(self.TOKEN_URL, self.ASPECTPOOL_URL)
        if not isinstance(data, dict) or not isinstance(data.get("Loot"), dict) or not data["Loot"]:
            return ErrorEmbed("Aspect pool data is temporarily unavailable. Please try again later.")

        if raid_key is None:
            embed = discord.Embed(
                title="Aspect Pool Overview",
                color=discord.Colour.from_rgb(255, 71, 77)
            )

            for key, name in self.ASPECT_POOL_NAME_MAP.items():
                raid = data["Loot"][self.ASPECT_POOL_API_MAP[key]]
                text = ""
                for item in raid.get("Mythic", []):
                    emoji_id = ASPECT_TO_EMOJI_MAP.get(data['Icon'][item]) or WARD_TO_EMOJI_MAP.get(item) or ""
                    icon = EMOJI_MAP.get(emoji_id, "")
                    text += f"- {icon} {item}\n"

                embed.add_field(name=f"{name} Mythic Aspects", value=text or "None", inline=False)

            embed.set_thumbnail(url=self.ASPECT_ICON_URL)
            return embed

        pool_key = self.ASPECT_POOL_API_MAP[raid_key]
        raid_data = data["Loot"].get(pool_key)
        if not raid_data:
            return ErrorEmbed(f"Aspect data for {pool_key} not found.")

        embed = discord.Embed(
            title=f"Aspect Pool: {self.ASPECT_POOL_NAME_MAP[raid_key]}",
            color=discord.Colour.from_rgb(255, 71, 77)
        )

        for rarity in ("Mythic", "Fabled", "Legendary"):
            items = raid_data.get(rarity, [])
            field = ""
            for item in items:
                emoji_id = ASPECT_TO_EMOJI_MAP.get(data['Icon'][item]) or WARD_TO_EMOJI_MAP.get(item) or ""
                field += f"- {EMOJI_MAP.get(emoji_id, '')} {item}\n"
            embed.add_field(name=f"{rarity} Aspects", value=field or "None", inline=False)

        embed.set_thumbnail(url=self.ASPECT_ICON_URL)
        return embed


    class AspectPoolSelect(discord.ui.Select):
        def __init__(self, cog: "Pools"):
            self.cog = cog
            options = [
                discord.SelectOption(label=name, value=key)
                for key, name in cog.ASPECT_POOL_NAME_MAP.items()
            ]
            super().__init__(placeholder="Choose an aspect pool...", options=options)

        async def callback(self, interaction: discord.Interaction):
            embed = await self.cog.build_aspect_embed(self.values[0])
            await interaction.response.edit_message(embed=embed, view=self.view)


    class AspectPoolView(discord.ui.View):
        def __init__(self, cog: "Pools"):
            super().__init__()
            self.add_item(Pools.AspectPoolSelect(cog))


    @app_commands.command(name="aspectpool", description="View current aspect pool for raids")
    @rate_limit_check()
    async def aspectpool(self, interaction: discord.Interaction):
        embed = await self.build_aspect_embed()
        view = self.AspectPoolView(self)
        await interaction.response.send_message(embed=embed, view=view)

async def setup(bot: commands.Bot):
    await bot.add_cog(Pools(bot))
