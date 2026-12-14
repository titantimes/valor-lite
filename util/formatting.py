import math


def formatTime(milliseconds: int) -> str:
    minutes, remainder = divmod(milliseconds, 60000)
    seconds, fraction = divmod(remainder, 1000)
    return f"{minutes}:{seconds:02}.{fraction:03}"

def human_format(number):
    units = ['', 'K', 'M', 'B', 'T']
    k = 1000.0

    if not number:
        number = 0

    try:
        magnitude = int(math.floor(math.log(number + 1e-8, k)))

        x = number / (k ** magnitude)

        v = int(x) if int(x) == x else round(x, 3)

        return f"{v}{units[magnitude]}"
    except ValueError:
        return "0"


