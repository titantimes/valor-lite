import discord, io, math, os, tempfile, time
from PIL import Image, ImageDraw, ImageFont

from core.settings import SettingsManager
from util.embeds import TextTableEmbed, PaginatedTextTable
from util.formatting import formatTime
from util.guilds import guild_tags_from_names
from util.mappings import UI_EMOJI_MAP, TIME_TRIALS, TIME_TRIAL_MEDALS
from util.requests import fetch_player_busts, request


FONT_PATHS = [
    "MinecraftRegular.ttf",
    "assets/MinecraftRegular.ttf",
    "assets/fonts/MinecraftRegular.ttf",
]


def _resolve_font_path() -> str:
    base_dir = os.path.dirname(os.path.dirname(__file__))

    for path in FONT_PATHS:
        candidates = [path, os.path.join(base_dir, path)]
        for candidate in candidates:
            if os.path.exists(candidate):
                return candidate
    return FONT_PATHS[0]


def assetp(filename: str) -> str:
    base_dir = os.path.dirname(os.path.dirname(__file__))
    candidates = [
        filename,
        os.path.join(base_dir, filename),
        os.path.join("assets", filename),
        os.path.join(base_dir, "assets", filename),
    ]
    for candidate in candidates:
        if os.path.exists(candidate):
            return candidate
    return filename


def format_board_table_text(
    headers: list[str],
    data: list[list[str]],
    page: int,
    title: str = "Leaderboard",
    show_rank: bool = True,
    rows_per_page: int = 10,
    rank_values: list[int] = None,
) -> str:
    start = page * rows_per_page
    end = start + rows_per_page
    sliced = [list(row) for row in data[start:end]]

    if show_rank:
        for i in range(len(sliced)):
            if rank_values and (i + start) < len(rank_values):
                rank_label = f"{rank_values[i + start]}."
            else:
                rank_label = f"{i + start + 1}."
            sliced[i] = [rank_label] + list(sliced[i])

    column_widths = [max(len(str(item)) for item in col) for col in zip(headers, *(sliced or [headers]))]

    def row_format(row: list[str]) -> str:
        cells = []
        for i, col in enumerate(row):
            value = str(col)
            if i < len(row) - 1:
                cells.append(f"{value:<{column_widths[i]}}")
            else:
                cells.append(value)
        return " ┃ ".join(cells).rstrip()

    header_row = row_format(headers)
    separator = "━╋━".join("━" * column_widths[i] for i in range(len(headers)))
    data_rows = [row_format(row) for row in sliced]

    total_pages = max(1, math.ceil(len(data) / rows_per_page))
    lines = [title, "", header_row, separator, *data_rows, "", f"Page {page + 1}/{total_pages}"]
    return "```isbl\n" + "\n".join(lines) + "\n```"


class BoardView(discord.ui.View):
    def __init__(
        self,
        user_id,
        data: list[tuple[str, int]],
        title: str = "Leaderboard",
        max_page: int = None,
        stat_counter: str = "Value",
        is_guild_board: bool = False,
        use_text_embed: bool = True,
        show_rank: bool = True,
        headers: list[str] = None,
        text_data: list[list[str]] = None,
        text_headers: list[str] = None,
        image_labels: list[str] = None,
        image_value_headers: list[str] = None,
        rank_values: list[int] = None,
    ):
        super().__init__()
        self.user_id = user_id
        self.data = data
        self.max_page = max_page if max_page is not None else math.ceil(len(data) / 10)
        self.title = title
        self.show_rank = show_rank
        if headers:
            self.headers = (["Rank"] + headers) if show_rank else headers
        else:
            self.headers = ["Name", stat_counter]
            if show_rank:
                self.headers.insert(0, "Rank")

        self.stat_counter = stat_counter
        self.is_guild_board = is_guild_board
        self.use_text_embed = use_text_embed
        self.text_data = text_data if text_data is not None else data
        self.image_labels = image_labels
        self.image_value_headers = image_value_headers
        self.rank_values = rank_values
        if text_headers is not None:
            self.text_headers = (["Rank"] + text_headers) if show_rank else text_headers
        else:
            self.text_headers = self.headers

        self.page = 0 

        setting = SettingsManager("user", user_id).get("preferred_leaderboard_output_type")
        self.is_fancy = True if setting == "image" else False


    @discord.ui.button(emoji=UI_EMOJI_MAP["left_arrow"], row=1)
    async def previous(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page -= 1
        if self.page < 0:
            self.page = 0
            await interaction.response.send_message("You are at the first page!", ephemeral=True)
        else:
            await self.update(interaction)


    @discord.ui.button(emoji=UI_EMOJI_MAP["right_arrow"], row=1)
    async def next(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page += 1
        if self.page > self.max_page:
            self.page = self.max_page
            await interaction.response.send_message("You are at the last page!", ephemeral=True)
        else:
            await self.update(interaction)


    @discord.ui.button(emoji=UI_EMOJI_MAP.get("newspaper", "📰"), row=1)
    async def toggle_table_view(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.is_fancy = not self.is_fancy
        await self.update(interaction)


    async def update(self, interaction: discord.Interaction):
        await interaction.response.defer()

        if self.is_fancy:
            board = await build_board(
                self.data,
                self.page,
                is_guild_board=self.is_guild_board,
                show_rank=self.show_rank,
                row_labels=self.image_labels,
                value_headers=self.image_value_headers,
                rank_values=self.rank_values,
            )
            await interaction.edit_original_response(content=None, embed=None, view=self, attachments=[board])
        else:
            if self.use_text_embed:
                start = self.page * 10
                end = start + 10
                sliced = [list(row) for row in self.text_data[start:end]]

                if self.show_rank:
                    for i in range(len(sliced)):
                        if self.rank_values and (i + start) < len(self.rank_values):
                            rank_label = f"{self.rank_values[i + start]}."
                        else:
                            rank_label = f"{i+start+1}."
                        sliced[i] = [rank_label] + list(sliced[i])

                embed = TextTableEmbed(self.text_headers, sliced, title=self.title, color=0x333333)
                await interaction.edit_original_response(content=None, embed=embed, view=self, attachments=[])
            else:
                table = format_board_table_text(
                    self.text_headers,
                    self.text_data,
                    self.page,
                    title=self.title,
                    show_rank=self.show_rank,
                    rank_values=self.rank_values,
                )
                await interaction.edit_original_response(content=table, embed=None, view=self, attachments=[])



class WarcountBoardView(discord.ui.View):
    def __init__(
        self,
        user_id,
        headers,
        rows,
        listed_classes,
        is_guild_board: bool = False,
        timeout=60,
    ):
        super().__init__(timeout=timeout)
        self.listed_classes = listed_classes

        self.page = 0
        self.headers = headers
        self.data = rows
        self.user_id = user_id

        self.is_guild_board = is_guild_board

        setting = SettingsManager("user", user_id).get("preferred_leaderboard_output_type")
        self.is_fancy = True if setting == "image" else False

        self.max_pages = math.ceil(len(rows) / 10)


    async def update_message(self, interaction: discord.Interaction):
        await interaction.response.defer()
        if self.is_fancy:
            content = await build_warcount_board(self.data, self.page, self.listed_classes)
            await interaction.edit_original_response(content="", view=self, attachments=[content])
        else:
            start, end = self.page * 10, (self.page + 1) * 10
            sliced = self.data[start:end]

            widths = [len(h) for h in self.headers]
            fmt = ' ┃ '.join(f'%{w}s' for w in widths)

            lines = [fmt % tuple(self.headers)]
            separator = ''.join('╋' if c == '┃' else '━' for c in lines[0])
            lines.append(separator)

            for row in sliced:
                lines.append(' ┃ '.join(str(cell).ljust(widths[i]) for i, cell in enumerate(row)))
            lines.append(separator)

            content = '```isbl\n' + '\n'.join(lines) + '```'
            await interaction.edit_original_response(content=content, view=self, attachments=[])


    @discord.ui.button(emoji=UI_EMOJI_MAP["left_arrow"])
    async def previous(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.page > 0:
            self.page -= 1
            await self.update_message(interaction)
        else:
            await interaction.response.send_message("You are at the first page!", ephemeral=True)


    @discord.ui.button(emoji=UI_EMOJI_MAP["right_arrow"])
    async def next(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.page < self.max_pages - 1:
            self.page += 1
            await self.update_message(interaction)
        else:
            await interaction.response.send_message("You are at the last page!", ephemeral=True)

    @discord.ui.button(emoji=UI_EMOJI_MAP.get("newspaper", "📰"))
    async def toggle_table_view(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.is_fancy = not self.is_fancy
        await self.update_message(interaction)



async def build_board(
    data: list[list],
    page: int,
    is_guild_board: bool = False,
    show_rank: bool = True,
    row_labels: list[str] = None,
    value_headers: list[str] = None,
    rank_values: list[int] = None,
) -> discord.File:
    data_list = []
    for i in range(len(data)):
        if rank_values and i < len(rank_values):
            rank = rank_values[i]
        else:
            rank = i + 1
        data_list.append([rank] + list(data[i]))

    value_columns = 1
    if data_list:
        value_columns = max(1, len(data_list[0]) - 2)

    rank_margin = 45
    model_margin = 115 if show_rank else 45
    name_margin = 205 if show_rank else 135

    if value_columns == 1:
        value_positions = [685]
        board_width = 730
    else:
        value_step = 110
        min_left_value_margin = 470
        board_width = max(730, (min_left_value_margin + (value_step * (value_columns - 1))) + 45)
        right_anchor = board_width - 45
        value_positions = [right_anchor - (value_step * (value_columns - 1 - idx)) for idx in range(value_columns)]

    font = ImageFont.truetype(_resolve_font_path(), 20)
    secondary_font = ImageFont.truetype(_resolve_font_path(), 16)
    header_font = ImageFont.truetype(_resolve_font_path(), 24)

    top_padding = 48 if value_headers else 0
    board_height = 695 + top_padding
    board = Image.new("RGBA", (board_width, board_height), (110, 110, 110))

    overlay = Image.open("assets/board_segment.png")
    overlay2 = Image.open("assets/board_segment_dark.png")
    if overlay.width != board_width - 10:
        overlay = overlay.resize((board_width - 10, overlay.height))
        overlay2 = overlay2.resize((board_width - 10, overlay2.height))
    overlay_toggle = True

    draw = ImageDraw.Draw(board)

    names = []
    for i in data_list:
        names.append(i[1])

    if is_guild_board:
        tags = (await guild_tags_from_names(names))[0]
    else:
        await fetch_player_busts(names)

    if value_headers:
        header_color = (242, 242, 242)
        header_bg = (120, 120, 120, 255)

        draw.rounded_rectangle(
            [(6, 6), (board_width - 6, 42)],
            radius=6,
            fill=header_bg,
        )

        draw.text(
            (name_margin, 10),
            "Name",
            font=header_font,
            fill=header_color,
            stroke_width=1,
            stroke_fill=(40, 40, 40),
        )
        for idx, header in enumerate(value_headers):
            if idx >= len(value_positions):
                break
            draw.text(
                (value_positions[idx], 10),
                str(header),
                font=header_font,
                fill=header_color,
                anchor="rt",
                stroke_width=1,
                stroke_fill=(40, 40, 40),
            )

    for i in range(1, 11):
        try:
            stat = data_list[(i - 1) + (page * 10)]
        except IndexError:
            continue

        height = ((i - 1) * 69) + 5 + top_padding

        board.paste(overlay if overlay_toggle else overlay2, (5, height), overlay)
        overlay_toggle = not overlay_toggle

        if is_guild_board:
            tag = tags[names.index(stat[1])]
            try:
                model_img = Image.open(f"assets/icons/guilds/{tag}.png", 'r').convert("RGBA")
            except FileNotFoundError:
                model_img = Image.new("RGBA", (64, 64))
        else:
            try:
                model_img = Image.open(f"/tmp/{stat[1]}_model.png", 'r').convert("RGBA")
            except Exception as e:
                model_img = Image.open(f"assets/unknown_model.png", 'r').convert("RGBA")
                print(f"Error loading image: {e}")

        model_img = model_img.resize((64, 64))
        board.paste(model_img, (model_margin, height), model_img.getchannel("A"))

        if show_rank:
            draw.text((rank_margin, height + 22), "#" + str(stat[0]), font=font)
        draw.text((name_margin, height + 22), str(stat[1]), font=font)
        if row_labels and (i - 1) + (page * 10) < len(row_labels):
            row_label = str(row_labels[(i - 1) + (page * 10)])
            draw.text((max(name_margin + 220, value_positions[0] - 95), height + 22), row_label, font=secondary_font)

        values = stat[2:]
        for idx, value in enumerate(values):
            if idx >= len(value_positions):
                break
            draw.text((value_positions[idx], height + 22), str(value), font=font, anchor="rt")

    with io.BytesIO() as img_binary:
        board.save(img_binary, 'PNG')
        img_binary.seek(0)
        file = discord.File(fp=img_binary, filename="board.png")

    return file


async def build_warcount_board(
    data: list[tuple],
    page: int,
    listed_classes: list[str],
    is_guild_board: bool = False,
) -> discord.File:
    start = page * 10
    end = start + 10
    sliced = data[start:end]

    template = Image.open("assets/warcount_template.png")
    rowheight = {1: 150, 2: 100, 3: 78}.get(len(sliced), 58)
    img = Image.new(template.mode, (template.width, 57 + rowheight * len(sliced)))
    img.paste(template.crop((0, 0, template.width, 57)), (0, 0))
    draw = ImageDraw.Draw(img)

    namesize = 28 if len(sliced) == 1 else 22 if len(sliced) <= 3 else 20
    statsize = 22 if len(sliced) == 1 else 18 if len(sliced) <= 3 else 16

    font_path = _resolve_font_path()

    def fitFont(size, values, width):
        font = ImageFont.truetype(font_path, size)
        while size > 1 and any(font.getlength(str(value)) > width for value in values):
            size -= 1
            font = ImageFont.truetype(font_path, size)
        return font

    namefont = fitFont(namesize, [row[1] for row in sliced], 220)
    statfont = fitFont(statsize, [value for row in sliced for value in row[3:-1]], 52)
    rankfont = fitFont(statsize + 2, [f"{row[0]}." for row in sliced], 54)
    guildfont = fitFont(statsize + 2, [row[2] for row in sliced], 96)
    totalfont = fitFont(statsize + 2, [row[-1] for row in sliced], template.width - 837)

    names = []
    for i in sliced:
        names.append(i[1])

    if is_guild_board:
        tags = (await guild_tags_from_names(names))[0]
    else:
        await fetch_player_busts(names)

    for index, row in enumerate(sliced):
        top = 57 + index * rowheight
        source = 60 if index % 2 == 0 else 118
        band = template.crop((0, source, template.width, source + 48))
        img.paste(band.resize((template.width, rowheight - 5)), (0, top))
        img.paste(template.crop((0, 109, template.width, 114)), (0, top + rowheight - 5))
        y = top + (rowheight - 5) // 2

        draw.text((62, y), f"{row[0]}.", "white", rankfont, anchor="rm")
        draw.text((153, y), row[1], "white", namefont, anchor="lm")

        if is_guild_board:
            tag = tags[names.index(row[1])]
            try:
                model_img = Image.open(f"assets/icons/guilds/{tag}.png", 'r').convert("RGBA")
                model_img = model_img.crop(model_img.getbbox())
            except FileNotFoundError:
                model_img = Image.new("RGBA", (54, 54))
        else:
            try:
                model_img = Image.open(f"/tmp/{row[1]}_model.png", 'r').convert("RGBA")
            except Exception as e:
                model_img = Image.open(f"assets/unknown_model.png", 'r').convert("RGBA")
                print(f"Error loading image: {e}")

        modelsize = min(54, rowheight - 5)
        model_img = model_img.resize((modelsize, modelsize))
        img.paste(model_img, (84, y - modelsize // 2), model_img.getchannel("A"))

        draw.text((445, y), row[2], "white", guildfont, anchor="mm")

        x = 0  # Offset for class warcount columns

        if "ARCHER" in listed_classes:
            draw.text((532, y), str(row[3 + x]), "white", statfont, anchor="mm")
            x += 1
        if "WARRIOR" in listed_classes:
            draw.text((593, y), str(row[3 + x]), "white", statfont, anchor="mm")
            x += 1
        if "MAGE" in listed_classes:
            draw.text((658, y), str(row[3 + x]), "white", statfont, anchor="mm")
            x += 1
        if "ASSASSIN" in listed_classes:
            draw.text((718, y), str(row[3 + x]), "white", statfont, anchor="mm")
            x += 1
        if "SHAMAN" in listed_classes:
            draw.text((780, y), str(row[3 + x]), "white", statfont, anchor="mm")
            x += 1

        draw.text((827, y), str(row[3 + x]), "white", totalfont, anchor="lm")

    img_binary = io.BytesIO()
    img.save(img_binary, 'PNG')
    img_binary.seek(0)

    return discord.File(fp=img_binary, filename="board.png")

async def get_player_avatar(username: str, uuid: str = None) -> Image.Image:
    tmp_path = os.path.join(tempfile.gettempdir(), f"{username}_model.png")
    legacy_tmp = f"/tmp/{username}_model.png"

    for path in (tmp_path, legacy_tmp):
        if os.path.exists(path) and time.time() - os.path.getmtime(path) < 86400:
            try:
                return Image.open(path).convert("RGBA")
            except Exception:
                pass

    target = uuid if uuid else username
    try:
        headers = {"User-Agent": "valor-bot/1.0"}
        model_data = await request(
            f"https://visage.surgeplay.com/bust/{target}.png",
            headers=headers,
            return_type="image",
        )
        if model_data:
            with open(tmp_path, "wb") as f:
                f.write(model_data)
            return Image.open(tmp_path).convert("RGBA")
    except Exception:
        pass

    unknown_path = assetp("unknown_model.png")
    if os.path.exists(unknown_path):
        try:
            return Image.open(unknown_path).convert("RGBA")
        except Exception:
            pass

    return Image.new("RGBA", (64, 64), (60, 60, 65, 255))


async def build_history_board(
    username: str,
    uuid: str,
    data: list[list[str]],
    page: int,
    rows_per_page: int = 10,
    total_guilds: int = None,
) -> discord.File:
    start = page * rows_per_page
    end = start + rows_per_page
    sliced = data[start:end]

    total_count = total_guilds if total_guilds is not None else len(data)
    total_pages = max(1, math.ceil(len(data) / rows_per_page))

    board_width = 820
    header_h = 75
    col_header_h = 32
    row_spacing = 68
    footer_h = 24
    rows_count = max(1, len(sliced))
    board_height = 8 + header_h + 10 + col_header_h + 8 + (rows_count * row_spacing) + footer_h + 8
    board = Image.new("RGBA", (board_width, board_height), (32, 34, 38))
    draw = ImageDraw.Draw(board)

    font_path = _resolve_font_path()
    title_font = ImageFont.truetype(font_path, 24)
    header_font = ImageFont.truetype(font_path, 17)
    font = ImageFont.truetype(font_path, 18)
    font_small = ImageFont.truetype(font_path, 15)
    font_sub = ImageFont.truetype(font_path, 14)
    font_tiny = ImageFont.truetype(font_path, 12)

    draw.rounded_rectangle(
        [(8, 8), (board_width - 8, 8 + header_h)],
        radius=8,
        fill=(42, 45, 52),
        outline=(58, 62, 72),
        width=1,
    )

    avatar_img = await get_player_avatar(username, uuid)
    avatar_img = avatar_img.resize((54, 54))
    mask = avatar_img.getchannel("A") if "A" in avatar_img.getbands() else None
    board.paste(avatar_img, (18, 18), mask)

    draw.text((84, 20), username, font=title_font, fill=(255, 255, 255))
    draw.text(
        (86, 48),
        f"Guild Membership Timeline  •  {total_count} Guilds Recorded",
        font=font_sub,
        fill=(160, 168, 185),
    )
    draw.text(
        (board_width - 24, 34),
        f"Page {page + 1}/{total_pages}",
        font=header_font,
        fill=(200, 205, 215),
        anchor="ra",
    )

    col_y = 8 + header_h + 8
    draw.rounded_rectangle(
        [(8, col_y), (board_width - 8, col_y + col_header_h)],
        radius=5,
        fill=(45, 48, 56),
    )
    draw.text((78, col_y + 8), "GUILD", font=header_font, fill=(210, 215, 225))
    draw.text((360, col_y + 8), "RANK", font=header_font, fill=(210, 215, 225))
    draw.text((515, col_y + 8), "JOINED", font=header_font, fill=(210, 215, 225))
    draw.text((675, col_y + 8), "LEFT", font=header_font, fill=(210, 215, 225))

    seg_path = assetp("board_segment.png")
    seg_dark_path = assetp("board_segment_dark.png")
    overlay = Image.open(seg_path)
    overlay2 = Image.open(seg_dark_path)
    ov1 = overlay.resize((board_width - 16, 64))
    ov2 = overlay2.resize((board_width - 16, 64))

    fallback_icon_path = assetp("icons/gamemodes/guild.png")
    if os.path.exists(fallback_icon_path):
        fallback_icon = Image.open(fallback_icon_path).convert("RGBA").resize((46, 46))
    else:
        fallback_icon = Image.new("RGBA", (46, 46), (70, 75, 85, 255))

    guild_names = [row[0] for row in sliced]
    tags, _ = await guild_tags_from_names(guild_names)
    rank_colors = {
        "owner": (255, 180, 0),
        "leader": (255, 180, 0),
        "chief": (255, 95, 95),
        "strategist": (85, 225, 255),
        "captain": (195, 115, 255),
        "recruiter": (100, 240, 120),
        "recruit": (215, 215, 225),
    }

    y_start = col_y + col_header_h + 6
    for idx, row in enumerate(sliced):
        guild = str(row[0])
        rank = str(row[1])
        joined = str(row[2])
        left = str(row[3])
        tag = tags[idx] if idx < len(tags) else None
        curr_y = y_start + (idx * row_spacing)
        seg = ov1 if idx % 2 == 0 else ov2
        board.paste(seg, (8, curr_y), seg)

        g_icon = fallback_icon
        if tag:
            icon_file = assetp(f"icons/guilds/{tag}.png")
            if os.path.exists(icon_file):
                try:
                    g_icon = Image.open(icon_file).convert("RGBA").resize((46, 46))
                except Exception:
                    g_icon = fallback_icon

        board.paste(g_icon, (20, curr_y + 9), g_icon.getchannel("A") if "A" in g_icon.getbands() else None)
        g_font = font if len(guild) <= 22 else font_small
        draw.text((78, curr_y + 22), guild, font=g_font, fill=(255, 255, 255))
        r_color = rank_colors.get(rank.lower(), (200, 200, 200))
        draw.text((360, curr_y + 22), rank, font=font, fill=r_color)
        draw.text((515, curr_y + 22), joined, font=font, fill=(215, 220, 230))
        l_color = (100, 245, 130) if left.lower() == "current" else (215, 220, 230)
        draw.text((675, curr_y + 22), left, font=font, fill=l_color)

    footer_y = y_start + (rows_count * row_spacing) + 4
    draw.text(
        (12, footer_y),
        "* Membership tracking updated 29 Sep 2026. Most entries at this date will be prior to it.",
        font=font_tiny,
        fill=(130, 136, 150),
    )

    with io.BytesIO() as img_binary:
        board.save(img_binary, "PNG")
        img_binary.seek(0)
        return discord.File(fp=img_binary, filename="history_board.png")


class HistoryBoardView(discord.ui.View):
    def __init__(
        self,
        user_id: int,
        username: str,
        uuid: str,
        rows: list[list[str]],
        headers: list[str] = None,
        timeout: int = 120,
    ):
        super().__init__(timeout=timeout)
        self.user_id = user_id
        self.username = username
        self.uuid = uuid
        self.data = rows
        self.headers = headers or ["Guild", "Rank", "Joined", "Left"]
        self.page = 0
        self.max_pages = max(1, math.ceil(len(rows) / 10))

        setting = SettingsManager("user", user_id).get("preferred_leaderboard_output_type")
        self.is_fancy = True if setting == "image" else False

    @discord.ui.button(emoji=UI_EMOJI_MAP["left_arrow"], row=1)
    async def previous(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.page > 0:
            self.page -= 1
            await self.update(interaction)
        else:
            await interaction.response.send_message("You are at the first page!", ephemeral=True)

    @discord.ui.button(emoji=UI_EMOJI_MAP["right_arrow"], row=1)
    async def next(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.page < self.max_pages - 1:
            self.page += 1
            await self.update(interaction)
        else:
            await interaction.response.send_message("You are at the last page!", ephemeral=True)

    @discord.ui.button(emoji=UI_EMOJI_MAP.get("newspaper", "📰"), row=1)
    async def toggle_table_view(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.is_fancy = not self.is_fancy
        await self.update(interaction)

    async def update(self, interaction: discord.Interaction):
        await interaction.response.defer()

        if self.is_fancy:
            board = await build_history_board(self.username, self.uuid, self.data, self.page)
            await interaction.edit_original_response(content=None, embed=None, view=self, attachments=[board])
        else:
            table = format_board_table_text(
                self.headers,
                self.data,
                self.page,
                title=f"Guild History of {self.username}",
                show_rank=False,
            )
            await interaction.edit_original_response(content=table, embed=None, view=self, attachments=[])

async def buildCompletionBoard(username: str, uuid: str, rows: list[tuple[str, int, int, str]]) -> discord.File:
    width = 820
    header = 78
    spacing = 37
    height = header + 14 + len(rows) * spacing + 10
    board = Image.new("RGBA", (width, height), (32, 34, 38))
    draw = ImageDraw.Draw(board)
    font = ImageFont.truetype(_resolve_font_path(), 17)
    small = ImageFont.truetype(_resolve_font_path(), 14)
    title = ImageFont.truetype(_resolve_font_path(), 24)

    draw.rounded_rectangle((8, 8, width - 8, header), radius=8, fill=(42, 45, 52), outline=(58, 62, 72))
    avatar = (await get_player_avatar(username, uuid)).resize((54, 54))
    board.paste(avatar, (18, 16), avatar.getchannel("A"))
    draw.text((84, 19), username, font=title, fill=(255, 255, 255))
    draw.text((86, 49), "Completionism", font=small, fill=(160, 168, 185))

    colors = {
        "level": (100, 160, 255),
        "profession": (200, 145, 245),
        "activity": (115, 220, 145),
        "overall": (255, 115, 115),
    }
    for index, (label, value, maximum, category) in enumerate(rows):
        y = header + 8 + index * spacing
        background = (45, 48, 56) if index % 2 == 0 else (39, 42, 49)
        draw.rounded_rectangle((8, y, width - 8, y + spacing - 3), radius=4, fill=background)
        percent = min(value / maximum, 1)
        color = ((85, 220, 230) if percent >= 0.96 else
                 (235, 95, 95) if percent < 0.3 else
                 (235, 195, 90) if percent < 0.8 else (105, 220, 135))
        draw.text((20, y + 8), label, font=font, fill=colors[category])
        draw.text((510, y + 8), f"{value:,} / {maximum:,}", font=font, fill=(235, 235, 240), anchor="ra")
        draw.text((610, y + 8), f"{percent:.2%}", font=font, fill=color, anchor="ra")
        draw.rounded_rectangle((630, y + 11, 790, y + 23), radius=5, fill=(65, 69, 78))
        progress = max(0, min(160, round(percent * 160)))
        if progress:
            draw.rounded_rectangle((630, y + 11, 630 + progress, y + 23), radius=5, fill=color)

    image = io.BytesIO()
    board.save(image, "PNG")
    image.seek(0)
    return discord.File(fp=image, filename="completion_board.png")

def buildTimeTrialProfile(username, avatar, trials, ranks, aggregate, overallrank, complete, completion, bestmount, mountstatus, mapnames):
    names = sorted(set(TIME_TRIALS) | set(trials) | set(mapnames))
    font = ImageFont.truetype(_resolve_font_path(), 18)
    small = ImageFont.truetype(_resolve_font_path(), 15)
    title = ImageFont.truetype(_resolve_font_path(), 29)
    large = ImageFont.truetype(_resolve_font_path(), 36)
    rankfont = ImageFont.truetype(_resolve_font_path(), 44)
    background = (27, 31, 39)
    panel = (40, 45, 55)
    white = (237, 241, 245)
    muted = (156, 169, 182)
    cyan = (91, 225, 228)
    medalcolors = {1: (100, 160, 255), 2: (235, 95, 95), 3: (248, 206, 93), 4: (248, 206, 93)}

    def header(image, subtitle):
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((14, 14, 886, 104), radius=12, fill=panel)
        portrait = avatar.resize((72, 72))
        image.paste(portrait, (25, 23), portrait)
        if subtitle:
            draw.text((110, 29), username, font=title, fill=white)
            draw.text((112, 67), subtitle, font=small, fill=muted)
        else:
            draw.text((110, 59), username, font=large, fill=white, anchor="lm")
        return draw

    overview = Image.new("RGBA", (900, 550), background)
    draw = header(overview, None)
    draw.rounded_rectangle((14, 120, 570, 250), radius=12, fill=panel)
    ranktext = f"#{overallrank:,}" if overallrank is not None else "Pending" if complete else "Unranked" #mismatch check will maybe change how this is done
    draw.text((34, 151), ranktext, font=rankfont, fill=cyan, anchor="lt")
    draw.text((548, 157), formatTime(aggregate) if aggregate is not None else "--", font=large, fill=white, anchor="rt")
    description = "Aggregate best times !!" if aggregate is not None else "Awaiting tracker update" if complete else f"Complete all the trials to rank"
    draw.text((34, 224), description, font=small, fill=muted)

    draw.rounded_rectangle((586, 120, 886, 250), radius=12, fill=panel)
    draw.text((606, 137), "BEST MOUNT", font=small, fill=muted)
    if bestmount:
        for index, mount in enumerate(bestmount[0]):
            x = 606 + index * 88
            draw.text((x, 180), mount.title(), font=small, fill=white)
    else:
        draw.text((606, 170), "--", font=title, fill=cyan)
    draw.text((606, 222), f"Avg rank #{bestmount[1]:.1f}" if bestmount else mountstatus, font=small, fill=muted)

    draw.rounded_rectangle((14, 266, 570, 500), radius=12, fill=panel)
    draw.text((34, 285), "TOP THREE TRACKED PLACEMENTS", font=small, fill=muted)
    best = sorted(
        (name for name in ranks if name in trials),
        key=lambda name: (ranks[name], trials[name]["bestTime"], name),
    )[:3]
    for index in range(3):
        y = 321 + index * 54
        if index < len(best):
            name = best[index]
            draw.text((34, y), name, font=font, fill=white)
            draw.text((433, y), f"#{ranks[name]:,}", font=font, fill=cyan, anchor="ra")
            draw.text((548, y), formatTime(trials[name]["bestTime"]), font=font, fill=white, anchor="ra")
        else:
            draw.text((34, y), "--", font=font, fill=muted)

    draw.rounded_rectangle((586, 266, 886, 394), radius=12, fill=panel)
    draw.text((606, 285), "BEST MEDALS", font=small, fill=muted)
    for index, medal in enumerate((4, 3, 2, 1)):
        x = 611 + index * 67
        count = sum(1 for result in trials.values() if result["medals"] == medal)
        draw.text((x, 322), TIME_TRIAL_MEDALS[medal], font=font, fill=medalcolors[medal])
        draw.text((x, 352), str(count), font=font, fill=white)

    draw.rounded_rectangle((586, 410, 886, 500), radius=12, fill=panel)
    draw.text((606, 426), "CHARACTER COMPLETIONS", font=small, fill=muted)
    completiontext = f"{completion[0]:,} / {completion[1]:,}" if completion else "Unavailable"
    draw.text((606, 455), completiontext, font=font, fill=white)
    draw.text((17, 520), "Rankings cover tracked players; press the flag for trial details.", font=small, fill=muted)

    detail = Image.new("RGBA", (900, 165 + len(names) * 32), background)
    draw = header(detail, "TIME TRIALS  /  ACCOUNT BESTS")
    draw.text((26, 120), "TRIAL", font=small, fill=muted)
    draw.text((575, 120), "TIME", font=small, fill=muted, anchor="ra")
    draw.text((730, 120), "TRACKED RANK", font=small, fill=muted, anchor="ra")
    draw.text((854, 120), "MEDAL", font=small, fill=muted, anchor="ra")
    for index, name in enumerate(names):
        y = 149 + index * 32
        draw.rounded_rectangle((14, y, 886, y + 29), radius=5, fill=panel if index % 2 == 0 else (34, 39, 48))
        result = trials.get(name)
        rank = ranks.get(name)
        draw.text((26, y + 5), name, font=small, fill=white)
        draw.text((575, y + 5), formatTime(result["bestTime"]) if result else "--", font=small, fill=white, anchor="ra")
        ranktext = f"#{rank:,}" if rank is not None else "Pending" if result else "--"
        draw.text((730, y + 5), ranktext, font=small, fill=cyan if rank is not None else muted, anchor="ra")
        medal = result["medals"] if result else None
        draw.text((854, y + 5), TIME_TRIAL_MEDALS.get(medal, "--"), font=small, fill=medalcolors.get(medal, muted), anchor="ra")

    images = []
    for image in (overview, detail):
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        images.append(buffer.getvalue())
    return images


class CompletionBoardView(discord.ui.View):
    def __init__(self, userid: int, username: str, uuid: str, rows: list[tuple[str, int, int, str]], text: str):
        super().__init__(timeout=120)
        self.username = username
        self.uuid = uuid
        self.rows = rows
        self.text = text
        self.isfancy = SettingsManager("user", userid).get("preferred_leaderboard_output_type") == "image"

    @discord.ui.button(emoji=UI_EMOJI_MAP.get("newspaper", "📰"), row=1)
    async def toggleTableView(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.isfancy = not self.isfancy
        await interaction.response.defer()
        if self.isfancy:
            board = await buildCompletionBoard(self.username, self.uuid, self.rows)
            await interaction.edit_original_response(content=None, embed=None, view=self, attachments=[board])
        else:
            await interaction.edit_original_response(content=self.text, embed=None, view=self, attachments=[])
