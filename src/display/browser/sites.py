"""Built-in offline pages. All coordinates are in the common browser viewport."""

from collections.abc import Callable
from enum import Enum
from itertools import batched
from textwrap import wrap
from typing import NamedTuple

import cv2
import numpy as np

from src.display.browser.art import INK, LINK, MUTED, POSITIVE, PURPLE, Drawing
from src.display.quantum_art import BLUE, ORANGE, TEAL, VIOLET
from src.font.color import ThemeColor, rgba
from src.font.outlines import ADVANCE

WHITE = 255  # Shared RGB332 white in both palettes.


class Brand(Enum):
    """Exact site inks, independent of terminal roles and the RGB332 grid."""

    MONO = ThemeColor("000000", "FFFFFF")
    GOOGLE_BLUE = rgba("4285F4")
    GOOGLE_RED = rgba("EA4335")
    GOOGLE_YELLOW = rgba("FBBC05")
    GOOGLE_GREEN = rgba("34A853")
    GITHUB = ThemeColor("24292E", "FFFFFF")
    WIKI_SILVER = rgba("DDDFE2")
    WIKI_HIGHLIGHT = rgba("F0F1F2")
    WIKI_SHADOW = rgba("B4B8BE")
    WIKI_SEAM = rgba("85898E")
    WIKI_LETTER = rgba("202122")
    DEEPSEEK = ThemeColor("4D6BFE", "6799FE")
    YOUTUBE = rgba("FF0033")
    X_BLUE = rgba("1D9BF0")
    X_LIKE = rgba("F91880")
    X_ACTION = ThemeColor("536471", "8B98A5")
    ANYWAY = rgba("F60C3E")
    TYPE_YELLOW = rgba("F2D056")
    TYPE_ICON = rgba("FBE16A")
    TYPE_BLACK = rgba("000000")
    TYPE_PAPER = ThemeColor("EDEAE4", "0E0E0D")
    TYPE_INK = ThemeColor("000000", "EDEAE4")
    TYPE_PANEL = ThemeColor("E2DCD3", "2B2926")
    TYPE_CHIP = ThemeColor("FFFFFF", "373632")
    TYPE_MUTED = ThemeColor("96928A", "A19E99")
    TYPE_TIME = ThemeColor("544F47", "D3D0C9")

    def ink(self, d: Drawing) -> int:
        return d.color(self.value)


class Layer(NamedTuple):
    color: Brand
    path: str
    backing: tuple[tuple[Brand | int, str], ...] = ()


class Logo:
    """Quadratic artwork in local coordinates. Width sets the scale at either size."""

    def __init__(self, width: int, height: int, *layers: Layer) -> None:
        self.width, self.height = width, height
        self.layers = layers

    def draw(self, d: Drawing, cx: int, cy: int, width: int) -> None:
        scale = width / self.width
        x, y = cx - width / 2, cy - self.height * scale / 2
        for layer in self.layers:
            backing = [
                (fill.ink(d) if isinstance(fill, Brand) else fill, path)
                for fill, path in layer.backing
            ]
            d.path(layer.path, x, y, scale, layer.color.ink(d), backing)


GOOGLE_ICON = Logo(
    100,
    100,
    Layer(Brand.GOOGLE_BLUE, "M51 41 H98 Q103 75 81 89 L65 76 Q76 70 78 60 H51 Z"),
    Layer(
        Brand.GOOGLE_GREEN,
        "M81 89 Q68 100 50 100 Q19 100 5 72 L22 59 Q29 80 50 80 Q59 80 65 76 Z",
    ),
    Layer(Brand.GOOGLE_YELLOW, "M5 72 Q-5 50 5 28 L22 41 Q19 50 22 59 Z"),
    Layer(Brand.GOOGLE_RED, "M5 28 Q19 0 50 0 Q71 0 84 13 L70 27 Q62 20 50 20 Q29 20 22 41 Z"),
)

GOOGLE = Logo(
    276,
    92,
    Layer(
        Brand.GOOGLE_BLUE,
        """
            M35 31 H69 Q70 34 70 38 Q70 53 60 62 Q51 71 36 71
            Q21 71 11 61 Q0 51 0 36 Q0 21 11 11 Q21 1 36 1 Q50 1 61 11
            L54 18 Q47 11 36 11 Q25 11 18 18 Q10 25 10 36 Q10 47 18 54
            Q25 61 36 61 Q47 61 54 54 Q59 49 60 41 H35 Z
            M207 30 V26 H217 V67 Q217 91 195 91 Q180 91 174 78 L183 74
            Q187 82 195 82 Q207 82 207 68 V65 Q202 71 193 71 Q184 71 178 64
            Q171 57 171 48 Q171 38 178 32 Q184 25 193 25 Q202 25 207 30 Z
            M195 34 Q189 34 185 38 Q181 42 181 48 Q181 54 185 58 Q189 62 195 62
            Q201 62 204 58 Q208 54 208 48 Q208 42 204 38 Q201 34 195 34 Z
        """,
    ),
    Layer(
        Brand.GOOGLE_RED,
        """
            M96 25 Q106 25 112 32 Q119 38 119 48 Q119 58 112 64 Q106 71 96 71
            Q86 71 80 64 Q73 58 73 48 Q73 38 80 32 Q86 25 96 25 Z
            M96 34 Q90 34 87 38 Q83 42 83 48 Q83 54 87 58 Q90 62 96 62
            Q102 62 105 58 Q109 54 109 48 Q109 42 105 38 Q102 34 96 34 Z
            M276 42 L245 55 Q248 62 257 62 Q264 62 269 56 L276 61 Q269 71 257 71
            Q247 71 241 64 Q234 58 234 48 Q234 38 240 32 Q246 25 256 25 Q270 25 276 42 Z
            M244 47 L265 38 Q262 33 256 33 Q251 33 247 37 Q243 41 244 47 Z
        """,
    ),
    Layer(
        Brand.GOOGLE_YELLOW,
        """
            M145 25 Q155 25 161 32 Q168 38 168 48 Q168 58 161 64 Q155 71 145 71
            Q135 71 129 64 Q122 58 122 48 Q122 38 129 32 Q135 25 145 25 Z
            M145 34 Q139 34 136 38 Q132 42 132 48 Q132 54 136 58 Q139 62 145 62
            Q151 62 154 58 Q158 54 158 48 Q158 42 154 38 Q151 34 145 34 Z
        """,
    ),
    Layer(Brand.GOOGLE_GREEN, "M221 3 H231 V70 H221 Z"),
)

# The ears, tail and body all open onto the background at the bottom.
GITHUB = Logo(
    320,
    320,
    Layer(
        Brand.GITHUB,
        """
            M160 0 Q226 0 273 47 Q320 94 320 160 Q320 213 289 255 Q259 296 211 312
            Q200 314 200 304 V260 Q200 240 189 231 Q226 227 243 210 Q262 192 262 152
            Q262 127 246 109 Q253 89 244 66 Q230 63 200 83 Q160 72 120 83
            Q92 64 76 66 Q67 89 75 109 Q58 127 58 152 Q58 191 77 210 Q94 227 131 231
            Q123 238 121 252 Q90 265 74 239 Q63 222 50 222 Q37 222 50 233
            Q59 239 66 256 Q76 282 120 274 V304 Q120 314 109 312
            Q61 296 31 255 Q0 213 0 160 Q0 94 47 47 Q94 0 160 0 Z
        """,
    ),
)

DEEPSEEK = Logo(
    540,
    392,
    Layer(
        Brand.DEEPSEEK,
        """
            M4 183 Q4 112 46 65 Q98 9 199 27 Q277 -2 289 17
            Q249 39 289 67 Q307 78 349 122 Q372 146 394 151 L402 126
            Q366 105 359 63 Q354 31 368 5 Q377 -9 383 12 Q386 26 409 37
            Q433 47 438 72 Q460 53 486 55 Q505 56 521 36 Q539 22 536 53
            Q533 89 509 111 Q487 131 451 136 Q445 236 376 315
            Q423 332 425 339 Q434 360 385 360 Q355 360 335 353
            Q286 392 210 392 Q134 392 72 335 Q4 272 4 183 Z
            M39 158 Q43 221 86 277 Q123 321 156 332 Q177 339 186 327
            Q189 324 182 313 Q167 282 184 285 Q198 285 249 323
            Q283 352 324 345 Q288 321 247 257 Q180 151 77 142 Q33 138 39 158 Z
            M283 161 Q274 171 294 173 Q313 175 309 197 Q307 214 324 225
            Q337 233 354 224 Q362 220 350 201 Q319 151 289 157 Z
            M282 190 Q282 197 289 197 Q296 197 296 190 Q296 183 289 183 Q282 183 282 190 Z
        """,
    ),
)

YOUTUBE = Logo(
    280,
    196,
    Layer(
        Brand.YOUTUBE,
        """
            M140 0 Q222 0 248 6 Q268 11 274 31 Q280 53 280 98 Q280 143 274 165
            Q268 185 248 190 Q222 196 140 196 Q58 196 32 190 Q12 185 6 165
            Q0 143 0 98 Q0 53 6 31 Q12 11 32 6 Q58 0 140 0 Z
            M112 56 V140 L185 98 Z
        """,
        ((WHITE, "M96 40 H200 V155 H96 Z"),),
    ),
)

X = Logo(
    240,
    225,
    Layer(
        Brand.MONO,
        """
            M0 0 H71 L133 83 L205 0 H227 L143 96 L234 225 H164 L98 135
            L19 225 H-3 L88 122 Z M31 16 L173 209 H203 L62 16 Z
        """,
    ),
)

# Six swept counters and a clear central hexagon make the over/under joins.
CHATGPT = Logo(
    242,
    240,
    Layer(
        Brand.MONO,
        """
            M103 0 Q127 0 145 17 Q154 14 164 14 Q189 14 206 31 Q224 48 224 74
            Q224 82 222 90 Q242 108 242 134 Q242 154 230 170 Q218 187 198 192
            Q193 213 177 227 Q161 240 139 240 Q115 240 97 223 Q88 226 78 226
            Q53 226 36 209 Q18 192 18 166 Q18 158 20 150 Q0 132 0 106
            Q0 86 12 70 Q24 53 44 48 Q49 27 65 13 Q81 0 103 0 Z
            M93 87 L153 52 Q157 49 162 52 L209 80 Q211 58 197 43 Q184 28 163 28
            Q152 28 141 34 L95 60 Q93 61 93 65 Z
            M200 176 Q228 164 228 134 Q228 108 206 94 L160 68 Q158 66 155 68
            L135 79 L196 114 Q200 116 200 122 Z
            M111 216 Q124 226 139 226 Q159 226 172 213 Q186 200 186 180
            V128 Q186 125 183 123 L163 112 V181 Q163 187 159 189 Z
            M149 153 L89 188 Q85 191 80 188 L33 160 Q31 182 45 197 Q58 212 79 212
            Q90 212 101 206 L147 180 Q149 179 149 175 Z
            M42 64 Q14 76 14 106 Q14 132 36 146 L82 172 Q84 174 87 172
            L107 161 L46 126 Q42 124 42 118 Z
            M131 24 Q118 14 103 14 Q83 14 70 27 Q56 40 56 60
            V112 Q56 115 59 117 L79 128 V59 Q79 53 83 51 Z
            M121 87 L93 104 V136 L121 153 L149 136 V104 Z
        """,
    ),
)


# The portal uses the small-cap W alone on the tab. The globe has a missing
# puzzle piece at the top, with an inset lip and letterforms on the front.
WIKI_W = """
    M0 0 H31 V4 Q20 4 24 13 L49 69 L61 43 L46 10 Q43 4 37 4 V0 H66
    V4 Q56 4 60 13 L68 31 L77 11 Q80 4 71 4 V0 H93 V4 Q86 4 82 13 L71 38
    L85 69 L109 12 Q112 4 101 4 V0 H128 V4 Q120 4 115 13 L82 90 H78
    L64 51 L46 90 H42 L9 12 Q5 4 0 4 Z
"""
WIKI_ICON = Logo(
    128,
    90,
    Layer(Brand.MONO, WIKI_W),
)
WIKI_TITLE = Logo(
    638,
    90,
    Layer(
        Brand.MONO,
        WIKI_W
        + """
            M133 16 H164 V20 Q155 20 155 26 V79 Q155 86 164 86 V90 H133 V86
            Q142 86 142 79 V26 Q142 20 133 20 Z
            M173 16 H205 V20 Q195 20 195 27 V53 L223 26 Q230 20 216 20 V16 H247 V20
            Q237 20 229 28 L208 49 L237 81 Q243 86 249 86 V90 H226 L195 55 V79
            Q195 86 205 86 V90 H173 V86 Q182 86 182 79 V27 Q182 20 173 20 Z
            M256 16 H287 V20 Q278 20 278 26 V79 Q278 86 287 86 V90 H256 V86
            Q265 86 265 79 V26 Q265 20 256 20 Z
            M297 16 H327 Q354 16 354 36 Q354 59 320 58 V54 Q341 54 341 37
            Q341 18 318 21 V79 Q318 86 330 86 V90 H297 V86 Q306 86 306 79 V27 Q306 20 297 20 Z
            M362 16 H419 V32 H415 Q413 21 403 21 H384 V49 H401 Q410 49 410 40 H414 V64
            H410 Q410 54 401 54 H384 V79 Q384 85 390 85 H404 Q416 85 420 72 H424
            L420 90 H362 V86 Q371 86 371 79 V27 Q371 20 362 20 Z
            M432 16 H463 Q506 16 506 52 Q506 90 463 90 H432 V86 Q441 86 441 79 V27
            Q441 20 432 20 Z M454 21 V79 Q454 85 463 85 Q492 85 492 53 Q492 21 463 21 Z
            M516 16 H547 V20 Q538 20 538 26 V79 Q538 86 547 86 V90 H516 V86
            Q525 86 525 79 V26 Q525 20 516 20 Z
            M555 90 V86 Q563 86 567 76 L598 0 H603 L628 76 Q631 86 638 86 V90 H605 V86
            Q618 86 613 75 L608 60 H581 L575 76 Q571 86 583 86 V90 Z
            M583 54 H606 L596 22 Z
        """,
    ),
)

GLOBE = """
    M52 2 L43 20 L38 31 Q51 28 47 43 L59 40 Q55 32 65 32 Q72 31 70 37
    L87 33 L81 18 L94 16 Q87 7 101 7 Q107 7 105 13 L142 4 Q146 -4 155 3
    Q180 14 193 46 Q205 80 196 111 Q185 151 145 172 Q106 192 63 176
    Q24 161 8 122 Q-9 81 10 43 Q23 16 44 5 Z
"""
WIKIPEDIA = Logo(
    200,
    183,
    Layer(
        Brand.WIKI_SEAM,
        GLOBE
        + """
            M48 6 Q25 20 12 45 Q-5 81 10 121 Q26 160 64 174 Q106 190 144 170
            Q183 150 194 110 Q203 80 191 47 Q179 16 155 5 L143 6 L102 16
            Q106 8 99 9 Q91 9 97 18 L84 20 L89 35 L67 40 Q71 33 65 34
            Q58 34 62 42 L44 46 Q49 31 35 35 Z
            M34 45 Q45 41 59 40 Q57 32 64 32 Q72 31 70 37 L87 33 L91 54
            L64 58 Q69 72 56 72 Q48 72 52 63 L32 65 Z
            M33 43 L33 48 Q28 53 30 76 Q17 69 20 81 Q22 89 30 86 L34 108 L39 118
            Q48 114 50 123 Q52 132 41 128 Q47 144 55 151 L63 162 L74 174 L69 172
            Q49 154 38 125 Q50 131 48 123 Q47 117 38 120 L32 108 L29 88 Q20 90 18 81
            Q16 68 28 73 Q26 48 33 43 Z
            M87 34 L91 43 Q102 32 108 40 Q113 46 94 49 L96 71 Q76 68 77 79
            Q78 89 90 82 Q97 83 100 99 L104 116 Q115 109 118 118 Q121 128 107 126
            L115 142 Q99 145 107 153 Q111 158 120 155 L133 173 L131 175 L118 157
            Q107 159 104 152 Q98 144 112 141 L104 124 Q119 127 116 118 Q114 112 103 119
            L98 100 Q95 85 90 84 Q76 92 75 79 Q74 66 94 69 L92 48 Q110 45 106 40
            Q102 35 90 46 L85 35 Z
            M121 10 L130 21 Q139 8 146 16 Q151 22 136 27 L144 41 L148 55
            Q165 41 165 56 Q165 64 151 64 L160 83 L164 98 Q178 90 178 101 Q176 109 165 107
            L168 124 Q157 126 162 134 Q165 137 169 134 L165 148 L162 150 L166 137
            Q155 137 159 127 L166 123 L163 105 Q175 110 176 101 Q176 93 163 101
            L158 84 L148 62 Q165 63 163 55 Q162 47 147 58 L142 42 L133 26
            Q149 20 144 16 Q140 11 130 24 L119 11 Z
            M4 60 L14 63 Q9 52 17 51 Q23 51 23 62 L53 59 Q49 71 57 70 Q67 69 61 57
            L92 53 L108 50 Q99 40 111 36 Q128 32 120 46 L143 40 L171 29 L169 24
            L178 23 L180 25 L172 26 L174 30 L143 42 L116 49 Q126 32 111 38
            Q101 41 111 51 L92 55 L64 59 Q69 72 57 72 Q47 72 50 61 L21 64
            Q22 52 17 53 Q11 54 17 65 L4 62 Z
            M2 96 Q17 105 33 106 L52 105 Q72 101 65 112 Q62 119 68 117
            Q78 116 73 103 L99 98 L126 93 Q115 77 132 75 Q147 73 139 89
            L159 82 L171 77 Q177 90 183 80 Q186 75 181 70 L195 58 L196 60
            L184 71 Q189 80 180 85 Q174 87 170 80 L159 84 L135 92 Q146 74 132 77
            Q119 78 129 94 L99 100 L76 105 Q80 117 68 119 Q59 120 64 111
            Q69 103 53 107 L33 108 Q14 106 2 98 Z
            M20 143 L45 147 Q42 133 54 137 Q63 140 61 147 L83 146 Q75 133 89 132
            Q101 133 96 144 L114 141 L138 135 Q152 131 147 142 Q151 146 156 139
            L155 130 L167 124 L192 107 L192 110 L157 131 Q161 146 150 146
            Q143 145 146 139 Q149 133 138 137 L93 147 Q99 134 89 134
            Q78 135 86 148 L59 149 Q60 138 52 138 Q44 138 48 149 L22 145 Z
        """,
        # A v1 gradient with a self-referencing foreground paints the entire
        # clip box in WebKit. Keep the relief in flat v0 layers instead.
        (
            (Brand.WIKI_SILVER, GLOBE),
            (
                Brand.WIKI_HIGHLIGHT,
                """
                M46 10 L36 35 L44 33 L45 44 L61 41 L65 34 L69 39 L87 34 L83 20
                L100 16 L124 12 Q162 44 145 86 Q130 127 73 129 Q22 129 13 88
                Q4 47 46 10 Z
                """,
            ),
            (
                Brand.WIKI_SHADOW,
                """
                M160 6 Q182 21 193 46 Q205 80 196 111 Q185 151 145 172
                Q106 192 63 176 Q24 161 8 122 Q-4 92 6 58 Q0 97 26 129
                Q57 166 105 159 Q151 152 172 116 Q201 62 160 6 Z
                """,
            ),
        ),
    ),
    Layer(
        Brand.WIKI_LETTER,
        """
            M106 57 L115 55 L115 56 L113 57 L122 68 L123 64 L117 56 L116 55 L124 53
            L124 54 L121 55 L124 61 L126 54 L124 53 L131 51 L130 53 L128 54 L125 62
            L130 68 L131 53 L130 52 L136 50 L134 53 L132 70 L130 71 L125 65 L123 73 L121 73 Z
            M48 99 L47 93 L50 96 L54 95 Q48 92 48 86 Q48 78 57 77 Q67 76 68 85
            Q69 91 64 94 L68 93 L70 89 L70 96 L62 97 L62 94 Q66 88 63 82
            Q61 77 56 79 Q50 81 53 90 L56 95 L57 98 Z
            M128 102 L138 99 L136 102 L139 112 L145 99 L142 98 L152 95 L150 98
            L154 112 L157 113 L146 116 L149 113 L146 102 L140 116 L143 117 L133 120 L135 117
            L131 103 Z
            M61 123 L64 122 L62 130 L64 129 L66 125 L68 125 L64 134 L68 132 L67 130
            L69 130 L71 135 L68 134 L67 135 L70 143 L67 143 L65 135 L61 137 L60 135
            L63 131 L59 132 Z M63 137 L65 137 L64 142 L62 142 Z M69 137 L71 136 L73 140 L71 140 Z
            M70 122 L73 122 L73 125 L76 124 L74 121 L77 120 L78 123 L82 122 L83 124
            L79 125 L80 128 L84 127 L84 129 L81 130 L82 133 L85 132 L85 134 L82 135
            L83 138 L87 137 L88 139 L76 142 L72 129 L69 132 L69 129 Z
            M74 126 L75 129 L78 128 L77 125 Z M76 131 L77 134 L80 133 L79 130 Z
            M77 136 L78 139 L81 138 L80 135 Z
            M140 140 L150 137 Q153 138 150 145 L149 154 L146 155 L147 142 L141 144 Z
            M14 79 Q6 73 9 69 L16 71 L13 72 L10 71 L12 75 L17 78 L16 86 Q13 93 8 84
            L9 81 L12 86 L14 85 Z
            M96 21 L108 18 L109 24 L104 31 L103 28 L106 22 L97 24 Z M99 19 L98 16 L101 16 L102 20 Z
            M114 19 L118 26 L117 30 L112 21 Z M114 25 L111 29 L110 26 L116 19 Z
            M149 13 Q153 8 157 15 L163 21 L161 23 L154 14 L153 15 L160 24 L158 25 Z
            M172 40 Q179 32 183 47 Q187 60 177 56 L171 50 L174 49 Q186 62 179 43 L176 40 Z
            M14 115 L21 118 L23 122 L17 120 L22 129 L20 130 Z
            M79 163 Q83 159 93 164 L97 169 Q91 178 84 171 L88 169 L92 171 L93 168 Z
        """,
    ),
)

# Example Domain has no brand mark. Use a document with a folded corner.
EXAMPLE_ICON = Logo(
    100,
    100,
    Layer(
        Brand.MONO,
        """
            M13 0 H60 L89 29 V100 H13 Z M24 10 V90 H78 V37 H51 V10 Z M61 15 V27 H73 Z
            M33 49 H69 V58 H33 Z M33 68 H61 V77 H33 Z
        """,
    ),
)


# Seven ribbons, the central play arrow and fine grooves cut into the
# record sleeve. The tab keeps just the record, like the site's favicon.
ANYWAY = Logo(
    625,
    625,
    Layer(
        Brand.ANYWAY,
        """
            M56 0 H569 Q625 0 625 56 V569 Q625 625 569 625 H56 Q0 625 0 569
            V56 Q0 0 56 0 Z
            M300 190 Q273 197 247 210 Q236 198 231 182 H240 Q258 180 248 163 L213 111 Q200 94 188 111
            L153 164 Q144 181 162 182 H168 Q174 218 192 243 Q162 262 127 270 L128 263 Q128 246 110 256
            L53 291 Q38 302 53 314 L102 354 Q120 368 122 350 L123 338 Q153 338 183 325 Q156 393 195 501
            L179 507 Q162 514 177 527 L238 575 Q256 587 262 566 L282 490 Q286 471 269 475 L257 479
            L253 467 Q305 478 349 437 L347 453 L338 452 Q320 451 329 470 L362 533 Q374 553 389 534
            L432 481 Q442 463 426 461 L415 460 Q419 428 414 393 Q450 429 488 439 L486 458
            Q485 477 504 468 L571 431 Q589 420 572 405 L515 356 Q497 342 495 363 L494 371
            Q478 363 467 350 Q504 298 469 238 Q491 228 470 209 L416 163 Q398 150 395 172 L394 185
            L368 182 Q375 157 373 125 H378 Q398 124 386 105 L352 53 Q340 38 328 53 L292 107
            Q283 124 301 125 H311 Q313 158 300 190 Z
            M307 110 L340 61 L372 110 H346 Q331 112 345 125 H358 Q360 154 352 182 Q334 182 317 186
            Q329 155 326 120 Q325 110 317 110 Z
            M167 167 L201 118 L234 168 H201 Q188 171 200 182 H215 Q229 226 274 246 V262 Q255 262 240 269
            Q186 236 182 176 Q181 166 167 167 Z
            M60 303 L113 270 Q109 288 124 286 Q163 281 201 255 L224 276 Q208 286 196 304 Q156 324 124 323
            L125 309 Q119 294 111 307 L109 341 Z
            M259 221 Q324 187 398 201 Q408 202 408 193 L410 177 L463 224 L402 260 L405 231
            Q403 216 390 228 L389 237 Q343 232 318 240 L292 222 Q278 214 273 228 Z
            M334 252 Q361 249 388 252 L387 266 Q390 284 407 275 L424 265 Q434 276 435 293
            Q443 307 450 293 Q450 272 437 257 L456 246 Q482 290 463 327 Q448 360 409 367 Q399 326 375 297
            Q388 281 334 252 Z
            M422 380 Q441 375 457 361 Q474 380 499 388 Q508 391 509 370 L565 418 L502 453 L506 411
            Q498 396 491 410 L490 424 Q452 414 422 380 Z
            M361 310 L365 307 Q411 367 400 458 L388 457 Q373 462 386 472 L418 475 L375 527 L344 468
            L354 469 Q363 469 363 459 L363 416 Q391 363 361 310 Z
            M188 415 Q205 444 237 459 L244 484 L225 490 Q215 501 229 505 L266 491 L247 564 L189 519
            L205 513 Q214 510 209 498 Q193 454 188 415 Z

            M274 277 H288 V237 L363 290 L288 342 V298 Q284 284 274 294 V319 Q232 323 232 367
            Q234 408 275 411 Q294 411 307 397 Q314 385 299 385 Q268 410 250 378 Q237 346 274 335 V350
            Q276 366 292 358 L348 319 Q376 372 346 417 Q319 456 272 454 Q225 453 201 409 Q177 364 204 319
            Q228 279 274 277 Z

            M237 313 Q254 301 273 301 V295 Q253 295 234 308 Z
            M243 320 Q256 311 273 311 V305 Q255 305 240 315 Z
            M266 420 Q292 426 315 404 L311 400 Q292 419 266 414 Z
            M260 428 Q293 438 322 410 L318 406 Q292 431 261 422 Z
            M254 436 Q295 449 329 416 L325 412 Q295 443 255 430 Z
            M222 213 Q215 202 211 183 H205 Q209 203 217 216 Z
            M191 282 L211 269 L207 265 L188 277 Z
            M183 275 L205 262 L201 258 L180 270 Z
            M295 224 Q305 220 322 217 L321 212 Q301 215 289 220 Z
            M306 231 Q320 227 334 225 L333 220 Q313 222 300 227 Z
            M318 237 Q327 235 342 233 L341 228 Q324 229 311 233 Z
            M450 252 L445 255 Q452 263 456 277 L462 275 Q457 261 450 252 Z
            M434 377 Q443 388 453 394 L457 390 Q446 383 439 374 Z
            M443 372 Q451 382 461 388 L465 384 Q454 377 448 369 Z
            M391 457 Q394 436 393 420 L387 421 Q388 446 385 456 Z
            M237 485 L230 463 L225 465 L232 487 Z
            M228 488 L222 470 L217 472 L223 490 Z
        """,
        ((WHITE, "M40 40 H585 V585 H40 Z"),),
    ),
)
ANYWAY_ICON = Logo(
    112,
    112,
    Layer(
        Brand.ANYWAY,
        """
            M18 0 H94 Q112 0 112 18 V94 Q112 112 94 112 H18 Q0 112 0 94 V18 Q0 0 18 0 Z
            M49 29 Q19 33 19 63 Q20 96 54 98 Q88 96 88 63 Q88 53 83 45 L91 39 Q95 36 89 32 L56 12
            Q49 9 49 17 Z
            M49 40 V48 Q33 53 38 69 Q46 86 64 75 Q68 68 61 67 Q48 73 48 62 Q48 59 51 58 L74 50
            Q85 82 55 88 Q30 87 29 64 Q29 45 49 40 Z
            M60 25 L78 36 L60 48 Z
        """,
        ((WHITE, "M10 10 H102 V103 H10 Z"),),
    ),
)


def thetype_mark(fill: Brand) -> Logo:
    # The tab uses a paler yellow than the masthead. A fine rim survives
    # in monochrome when the backing disc is absent.
    return Logo(
        34,
        34,
        Layer(
            Brand.TYPE_BLACK,
            "M13.3 10 H20.6 V12.4 H13.3 Z M9 14.6 H11.8 V24.7 H9 Z M22.2 14.6 H25 V24.7 H22.2 Z",
            (
                (
                    fill,
                    "M17 1 Q24 1 28.4 5.6 Q33 10 33 17 Q33 24 28.4 28.4 Q24 33 17 33 "
                    "Q10 33 5.6 28.4 Q1 24 1 17 Q1 10 5.6 5.6 Q10 1 17 1 Z",
                ),
            ),
        ),
        Layer(
            Brand.TYPE_YELLOW,
            """
                M17 0 Q24 0 29 5 Q34 10 34 17 Q34 24 29 29 Q24 34 17 34
                Q10 34 5 29 Q0 24 0 17 Q0 10 5 5 Q10 0 17 0 Z
                M17 1.5 Q10.6 1.5 6 6 Q1.5 10.6 1.5 17 Q1.5 23.4 6 28 Q10.6 32.5 17 32.5
                Q23.4 32.5 28 28 Q32.5 23.4 32.5 17 Q32.5 10.6 28 6 Q23.4 1.5 17 1.5 Z
            """,
        ),
    )


THE_TYPE_ICON = thetype_mark(Brand.TYPE_ICON)
THE_TYPE_MARK = thetype_mark(Brand.TYPE_YELLOW)

# The reversed 字 and the edges of the metal sort form a single counter
# in the black TypeChat banner. Its face stays open in monochrome.
TYPECHAT = Logo(
    690,
    720,
    Layer(
        Brand.TYPE_BLACK,
        """
            M40 338 V721 H46 V344 L269 595 V721 H275 V596 L638 504 V721 H644 V503 L644 500 L643 498
            L642 498 L540 401 V369 Q540 367 539 367 Q538 367 538 367 L536 359 L503 366 L454 320
            V295 Q454 294 454 293 Q449 278 416 272 L402 269 L393 261 Q392 260 390 260 L378 263
            Q368 257 358 244 Q356 242 355 242 Q353 243 353 253 V268 L267 287 Q267 281 258 273 V239
            Q258 238 258 237 Q256 236 254 237 L254 238 Q193 251 190 268 Q190 268 190 269
            Q189 269 189 270 V303 L145 313 L121 303 Q113 300 110 304 Q103 313 98 322 L44 334
            L43 333 L42 334 Q41 335 40 336 L39 337 Z
            M342 449 L407 529 Q420 547 467 542 L273 591 L48 339 L96 328 Q93 337 92 345
            Q91 345 91 347 V385 Q91 386 92 387 Q109 396 119 391 Q137 385 188 380 V407
            Q188 409 191 409 Q194 409 197 409 Q183 434 182 439 Q182 440 182 440 V484
            Q182 486 184 486 Q185 486 185 486 Z
            M522 449 L522 448 471 459 Q452 462 442 450 L423 431 L537 406 L636 500 L504 533
            Q504 505 523 496 Q524 495 524 494 V451 Q524 449 522 449 Z
            M362 318 L254 342 227 331 Q223 329 216 336 Q207 345 201 351 Q173 337 155 325 L336 286
            L362 281 Z
            M346 414 L409 476 Q418 485 428 490 Q451 503 499 495 V532 Q426 547 411 527
            Q411 527 411 526 L346 446 Z
            M187 445 L326 416 341 413 V444 L187 481 Z
            M419 427 L392 402 494 379 533 372 Q534 372 535 372 V401 Z
            M497 368 L383 393 366 377 398 358 Q399 357 399 356 V346 Q425 355 453 340
            Q454 339 454 338 V327 Z
            M302 381 V408 L295 412 L294 412 Q274 400 213 403 Q205 400 201 404 Q197 404 193 404 V375
            Q197 375 205 374 Q247 364 306 379 L304 379 Q302 378 302 381 Z
            M362 373 L348 360 Q330 367 316 374 L263 352 L337 335 L395 327 V355 Z
            M187 369 Q186 371 187 373 Q187 373 188 374 V375 Q135 380 117 387 Q109 390 95 384 V352
            Q100 354 111 352 Q150 338 198 354 Q188 365 187 369 Z
            M399 341 V324 Q399 322 398 322 L396 311 L367 317 V282 Q392 305 422 308 Q442 309 450 303
            V337 Q424 350 399 341 Z
            M504 509 V491 Q504 490 503 489 Q494 481 494 474 Q495 466 506 459 L520 454 V493
            Q509 498 504 509 Z
            M223 407 Q268 406 286 414 L254 421 Z
            M306 386 L319 389 334 403 306 409 Z
            M194 281 Q204 291 225 295 L226 296 L194 301 Z
            M254 246 V269 Q247 260 248 253 Z
            M392 268 L387 267 390 266 Z
        """,
        (
            (WHITE, "M20 220 H1360 V490 H660 V721 H20 Z"),
            (Brand.TYPE_YELLOW, "M690 510 H1250 V620 H690 Z"),
        ),
    ),
)


def search(d: Drawing, y: int, w: int = 9160) -> None:
    x = 6400 - w // 2
    d.box(x, y, w, 1110, MUTED, radius=555, stroke=48)
    d.dot(x + 551, y + 480, 190, INK, stroke=60)
    d.line([(x + 669, y + 616), (x + 855, y + 802)], 68, INK)
    d.box(x + 1165, y + 255, 43, 595, LINK)
    d.box(x + w - 765, y + 215, 244, 461, BLUE, radius=121)
    d.line(
        [
            (x + w - 893, y + 457),
            (x + w - 893, y + 618),
            (x + w - 753, y + 770),
            (x + w - 531, y + 770),
            (x + w - 390, y + 618),
            (x + w - 390, y + 457),
        ],
        45,
        POSITIVE,
    )
    d.box(x + w - 663, y + 764, 45, 145, POSITIVE)


def google(d: Drawing) -> None:
    d.text("Gmail   Images", 7430, 2690, 416)
    for i in range(3):
        for j in range(3):
            d.dot(11400 + 172 * i, 2650 + 172 * j, 53)

    GOOGLE.draw(d, 6400, 5130, 8070)
    search(d, 7020)
    d.button("Google Search", 1230, 8760, 4420, INK)
    d.button("I'm Feeling Lucky", 6010, 8760, 5560, LINK)
    d.box(570, 10630, 11660, 37, MUTED)
    d.text("About    Store", 650, 11040, 406, MUTED)
    d.text("Privacy    Terms", 8130, 11040, 406, MUTED)


def github(d: Drawing) -> None:
    GITHUB.draw(d, 1150, 3160, 1120)
    d.text("GitHub", 1990, 2790, 905, Brand.GITHUB.ink(d), bold=True)
    d.text("Issues   Pull requests", 6580, 3020, 408, MUTED)
    d.box(555, 4120, 11690, 40, MUTED)
    d.text("stone-zeng /", 650, 4610, 541, LINK)
    d.text("opentype-os", 4870, 4610, 541, LINK, bold=True)
    d.box(9610, 4450, 2360, 680, MUTED, radius=335, stroke=41)
    d.text("Public", 10790, 4640, 428, MUTED, center=True)
    d.text("<> Code", 700, 5710, 505, bold=True)
    d.text("Actions   Security   Insights", 3500, 5710, 475, MUTED)
    d.box(580, 6390, 11640, 38, MUTED)
    d.box(670, 6310, 2250, 118, ORANGE)
    d.box(650, 6880, 11500, 2340, MUTED, radius=175, stroke=41)
    for i, (label, note) in enumerate(
        (("main", "Latest commit"), ("src/", "OpenType machine"), ("docs/", "User guide"))
    ):
        y = 7100 + 765 * i
        if i:
            d.box(665, y - 230, 11470, 32, MUTED)
            d.box(1080, y + 60, 475, 310, BLUE, radius=42)
            d.box(1080, y - 12, 229, 135, BLUE, radius=24)
        else:
            d.line([(1070, y + 170), (1550, y + 170)], 52, POSITIVE)
            d.dot(1310, y + 170, 130, POSITIVE)
        d.text(label, 1900, y, 490, bold=True)
        d.text(note, 5500, y + 30, 425, MUTED)
    d.text("README.md", 710, 9770, 445, POSITIVE, bold=True)
    d.text("An operating system inside a font.", 710, 10510, 520)


def wikipedia(d: Drawing) -> None:
    WIKI_TITLE.draw(d, 6400, 3240, 6500)
    d.text("The Free Encyclopedia", 6400, 3960, 450, MUTED, center=True)
    WIKIPEDIA.draw(d, 6400, 6760, 4170)
    for i, (lang, other) in enumerate(
        (("English", "Deutsch"), ("Español", "Italiano"), ("Français", "Português"))
    ):
        for cx, name in ((2380, lang), (10420, other)):
            d.text(name, cx, 5100 + 1420 * i, 560, LINK, bold=True, center=True)
            d.box(cx - 810, 5730 + 1420 * i, 1620, 37, MUTED)
    search(d, 9140, 8280)
    d.text("Read in your language", 6400, 10840, 476, LINK, center=True)


def example(d: Drawing) -> None:
    d.box(1000, 4110, 10800, 5510, MUTED, radius=430, stroke=50)
    d.box(1660, 4850, 1190, 100, BLUE)
    d.text("Example Domain", 1640, 5440, 1010, bold=True)
    d.text("This domain is for use in", 1680, 6870, 527)
    d.text("documentation examples.", 1680, 7620, 527)
    d.text("Learn more  ->", 1680, 8650, 510, LINK, bold=True)
    d.box(1680, 9140, 3650, 43, LINK)


def composer(d: Drawing, prompt: str, color: int) -> None:
    d.box(1110, 7880, 10580, 2040, MUTED, radius=490, stroke=54)
    d.text(prompt, 1630, 8350, 554, MUTED)
    d.box(1795, 9150, 55, 425, color)
    d.box(1610, 9335, 425, 55, color)
    d.dot(10920, 9170, 440, color, stroke=63)
    d.line([(10920, 9410), (10920, 8940)], 73, color)
    d.line([(10722, 9130), (10920, 8930), (11118, 9130)], 73, color)


def deepseek(d: Drawing) -> None:
    DEEPSEEK.draw(d, 6400, 4110, 3430)
    d.text("deepseek", 6400, 5650, 1050, Brand.DEEPSEEK.ink(d), center=True, bold=True)
    d.text("How can I help you today?", 6400, 6820, 523, center=True)
    composer(d, "Message DeepSeek", LINK)
    for left, label in ((1460, "DeepThink"), (5220, "Search")):
        d.box(left, 10320, 3380, 755, LINK, radius=380, stroke=46)
        d.text(label, left + 1690, 10542, 445, LINK, center=True)


def youtube(d: Drawing) -> None:
    red = Brand.YOUTUBE.ink(d)
    YOUTUBE.draw(d, 1480, 3285, 1580)
    d.text("YouTube", 2520, 2930, 935, Brand.MONO.ink(d), bold=True, width=0.86)
    d.box(6770, 2840, 5250, 900, MUTED, stroke=43, radius=450)
    d.text("Search", 7150, 3100, 469, MUTED)
    d.dot(11440, 3220, 160, MUTED, stroke=48)
    d.line([(11545, 3325), (11703, 3483)], 50, MUTED)
    d.box(620, 4270, 11560, 42, MUTED)
    d.text("All    Music    Gaming    Live", 800, 4720, 520, bold=True)
    d.box(750, 5300, 1040, 84, red)
    for i, (title, color, length) in enumerate(
        (("Font tour", PURPLE, "3:14"), ("Pixel art", TEAL, "6:40"))
    ):
        x, y = 740 + 5910 * i, 5840
        d.box(x, y, 5400, 3180, color, stroke=59, radius=234)
        if not i:
            d.text("Aa", x + 520, y + 590, 2080, PURPLE, bold=True)
            d.box(x + 430, y + 2250, 2960, 57, VIOLET)
        else:
            d.pixels(
                (
                    "01100000000",
                    "01100001000",
                    "00000011100",
                    "00010110110",
                    "00111000011",
                    "01101110111",
                    "11000111111",
                    "11111111111",
                ),
                x + 575,
                y + 660,
                226,
                TEAL,
            )
        d.dot(x + 4190, y + 1360, 633, color, stroke=63)
        d.polygon([(x + 3987, y + 1037), (x + 4552, y + 1360), (x + 3987, y + 1683)], color)
        d.text(length, x + 3800, y + 2450, 488, bold=True)
        d.box(x + 160, y + 3121, 3470 - i * 2000, 75, red)
        d.dot(x + 320, 9830, 310, color)
        d.text(title, x + 880, 9640, 580, bold=True)
        d.text("OpenType OS", x + 890, 10470, 445, MUTED)


X_POST = "x.com/xiangdong_zeng/status/2136542240889774455"
X_INTRO = "Introducing OpenType OS, a full-fledged OS in a single font."
X_FEATURES = (
    "CPU, RAM, filesystem, shell, brainfuck, qr-code, video player, games, font editor, "
    "and even an LLM: it’s just a font!"
)


def x_author(d: Drawing, y: int) -> None:
    blue = Brand.X_BLUE.ink(d)
    d.dot(1280, y, 545, blue, stroke=65)
    d.text("XZ", 1280, y - 155, 446, blue, bold=True, center=True)
    d.text("Xiangdong Zeng", 2130, y - 500, 622, Brand.MONO.ink(d), bold=True)
    d.text("@xiangdong_zeng", 2130, y + 130, 474, MUTED)
    d.text("Dec 25, 2026", 8560, y - 290, 470, MUTED)


def x_text(d: Drawing, paragraphs: tuple[str, ...], y: int, size: int, leading: int) -> None:
    ink = Brand.MONO.ink(d)
    columns = 11_280 * 1000 // (size * ADVANCE)
    for paragraph in paragraphs:
        for line in wrap(paragraph, width=columns):
            d.text(line, 760, y, size, ink)
            y += leading
        y += 100


def x_attachment(d: Drawing, y: int) -> None:
    # Static video preview, shared by the timeline and the post.
    blue = Brand.X_BLUE.ink(d)
    d.box(730, y, 11340, 1540, MUTED, radius=260, stroke=36)
    d.dot(1650, y + 770, 490, blue)
    d.path(
        "M-118 -228 V228 L235 0 Z",
        1650,
        y + 770,
        1,
        blue,
        ((WHITE, "M-210 -290 H270 V290 H-210 Z"),),
    )
    d.text("OpenType OS", 2570, y + 360, 568, Brand.MONO.ink(d), bold=True)
    d.text("Video", 2570, y + 950, 398, MUTED)
    d.text("$ echo Hello;", 8050, y + 400, 472, POSITIVE, bold=True)
    d.text("> Hello", 8050, y + 930, 416, MUTED)
    d.box(7440, y + 200, 36, 1140, MUTED)


def x_actions(d: Drawing) -> None:
    # Reply, repost, like and bookmark counts from the same offline snapshot.
    color = Brand.X_ACTION.ink(d)
    like = Brand.X_LIKE.ink(d)
    # The icons and counts use the same local grid as the reference strip.
    left, top, scale = 508, 10290, 12
    d.path(
        """
            M60 55 H65 Q81 55 81 70 Q81 79 72 83 L59 92 V85 Q44 84 44 70 Q44 56 60 55 Z
            M60 59 Q48 59 48 70 Q48 81 63 81 V85 L71 79 Q77 76 77 70 Q77 59 65 59 Z
            M308 66 L316 58 L324 66 L321 69 L318 65 V80 Q318 85 323 85 H333 V89 H323
            Q314 89 314 80 V65 L311 69 Z
            M328 58 H338 Q347 58 347 67 V82 L350 78 L353 81 L345 89 L337 81 L340 78
            L343 82 V67 Q343 62 338 62 H328 Z
            M850 94 V60 Q850 55 855 55 H875 Q880 55 880 60 V94 L865 83 Z
            M854 86 L865 78 L876 86 V59 H854 Z
        """,
        left,
        top,
        scale,
        color,
    )
    d.path(
        "M598 59 Q608 50 615 59 Q624 71 598 91 Q572 71 581 59 Q588 50 598 59 Z",
        left,
        top,
        scale,
        like,
    )
    for x, count, fill in (
        (93, "13", color),
        (361, "28", color),
        (629, "128", like),
        (896, "103", color),
    ):
        d.text(count, left + scale * x, top + scale * 64, 380, fill, width=0.85)


def timeline(d: Drawing) -> None:
    ink = Brand.MONO.ink(d)
    X.draw(d, 6400, 3380, 1790)
    d.text("For you", 3370, 4630, 586, ink, bold=True, center=True)
    d.text("Following", 9430, 4630, 586, MUTED, center=True)
    d.box(630, 5390, 11540, 32, MUTED)
    d.box(2150, 5310, 2440, 114, Brand.X_BLUE.ink(d), radius=57)
    x_author(d, 6350)
    x_text(d, (X_INTRO,), 7190, 560, 720)
    x_attachment(d, 8700)
    d.box(630, 10590, 11540, 28, MUTED)
    x_actions(d)


def post(d: Drawing) -> None:
    ink = Brand.MONO.ink(d)
    d.line([(1060, 2590), (760, 2870), (1060, 3150)], 74, ink)
    d.line([(760, 2870), (1430, 2870)], 74, ink)
    d.text("Post", 1830, 2650, 644, ink, bold=True)
    X.draw(d, 6400, 2870, 950)
    for x in (11230, 11510, 11790):
        d.dot(x, 2870, 66, MUTED)
    d.box(630, 3450, 11540, 32, MUTED)
    x_author(d, 4220)
    x_text(d, (X_INTRO, X_FEATURES), 5090, 514, 650)
    x_attachment(d, 9140)
    x_actions(d)


def chatgpt(d: Drawing) -> None:
    CHATGPT.draw(d, 6400, 4520, 2490)
    d.text("ChatGPT", 6400, 2520, 490, MUTED, center=True, bold=True)
    d.text("What can I help with?", 6400, 6260, 762, center=True, bold=True)
    composer(d, "Ask anything", INK)
    d.text("Explain    Write    Code", 6400, 10680, 493, LINK, center=True)


# Fixed lettering on a 20-unit grid, shared by the two podcast pages.
# Each tuple is a stroke, with alternating x and y coordinates.
SPEECH = ((2, 1, 5, 4), (1, 7, 4, 7, 4, 17, 7, 14))
HAND = ((4, 0, 4, 19, 1, 19), (0, 5, 7, 5), (0, 13, 7, 10))
ROOF = ((9, 0, 10, 3), (2, 7, 2, 3, 18, 3, 18, 7))
PERSON = ((6, 0, 3, 6, 0, 10), (4, 5, 4, 20))
LETTERING: dict[str, tuple[tuple[float, ...], ...]] = {
    "设": (
        *SPEECH,
        (7, 8, 10, 5, 10, 2, 16, 2, 16, 7, 20, 7),
        (7, 10, 18, 10, 16, 14, 12, 17, 7, 19),
        (9, 10, 12, 15, 16, 18, 20, 19),
    ),
    "计": ((2, 1, 5, 4), (1, 7, 4, 7, 4, 17, 8, 14), (7, 8, 20, 8), (13, 0, 13, 20)),
    "网": (
        (2, 20, 2, 2, 18, 2, 18, 19, 15, 19),
        (4, 6, 9, 15),
        (9, 5, 7, 11, 4, 16),
        (11, 6, 16, 15),
        (16, 5, 14, 11, 11, 16),
    ),
    "摘": (
        *HAND,
        (12, 0, 13, 3),
        (7, 3, 20, 3),
        (10, 3, 11, 7),
        (17, 3, 15, 7),
        (8, 20, 8, 7, 19, 7, 19, 19, 16, 19),
        (10, 10, 17, 10),
        (13, 8, 13, 13),
        (11, 13, 16, 13, 16, 16, 11, 16, 11, 13),
    ),
    "播": (
        *HAND,
        (8, 2, 18, 1),
        (9, 3, 11, 6),
        (18, 3, 16, 6),
        (7, 6, 20, 6),
        (13, 2, 13, 11),
        (12, 6, 7, 11),
        (14, 6, 20, 10),
        (9, 19, 9, 12, 18, 12, 18, 19, 9, 19),
        (9, 15.5, 18, 15.5),
        (13.5, 12, 13.5, 19),
    ),
    "客": (
        *ROOF,
        (8, 5, 6, 8, 3, 10),
        (7, 7, 15, 7, 11, 11, 6, 13, 0, 14),
        (6, 8, 10, 11, 15, 13, 20, 14),
        (5, 20, 5, 14, 15, 14, 15, 20),
        (5, 19, 15, 19),
    ),
    "繁": (
        (3, 0, 0, 4),
        (2, 1.5, 10, 1.5),
        (9, 10, 9.5, 4, 3, 4, 2, 9, 10, 9),
        (0, 6.5, 11, 6.5),
        (5, 4, 6, 6),
        (5, 7, 6, 9),
        (14, 0, 11, 5),
        (13, 3, 20, 3),
        (18, 3, 16, 7, 11, 10),
        (13, 4, 15, 7, 20, 10),
        (9, 10, 4, 13, 12, 13),
        (15, 11, 8, 14, 3, 15.5, 17, 15),
        (15, 13, 18, 16),
        (10, 15, 10, 20, 7, 20),
        (6, 17, 1, 20),
        (14, 17, 19, 20),
    ),
    "简": (
        (4, 0, 0, 5),
        (3, 2, 9, 2),
        (5, 2, 7, 5),
        (13, 0, 10, 5),
        (12, 2, 20, 2),
        (15, 2, 17, 5),
        (3, 6, 6, 9),
        (2, 9, 2, 20),
        (8, 7, 18, 7, 18, 19, 15, 19),
        (6, 17, 6, 10, 14, 10, 14, 17, 6, 17),
        (6, 13.5, 14, 13.5),
    ),
    "字": (*ROOF, (5, 7, 15, 7, 10, 11, 10, 19, 6, 19), (0, 13, 20, 13)),
    "谈": (
        *SPEECH,
        (10, 1, 8, 5),
        (19, 1, 16, 5),
        (13.5, 0, 13, 5, 11, 8, 7, 10),
        (13, 5, 20, 10),
        (10, 11, 8, 15),
        (19, 11, 16, 15),
        (13.5, 10, 13, 15, 11, 18, 6, 20),
        (13, 13, 16, 18, 20, 20),
    ),
    "畅": (
        (1, 16, 1, 4, 8, 4, 8, 15),
        (1, 9, 8, 9),
        (1, 14, 8, 14),
        (4.5, 0, 4.5, 20),
        (10, 2, 19, 2, 11, 9, 20, 9, 19, 18, 18, 19, 15, 19),
        (13, 9, 11, 14, 8, 17),
        (17, 9, 15, 15, 11, 20),
    ),
    "全": (
        (0, 8, 5, 5, 10, 0, 15, 5, 20, 8),
        (4, 8, 16, 8),
        (10, 8, 10, 19),
        (3, 13, 17, 13),
        (1, 19, 19, 19),
    ),
    "球": (
        (0, 3, 7, 3),
        (0, 9, 7, 9),
        (4, 3, 4, 16),
        (0, 17, 7, 15),
        (8, 5, 20, 5),
        (13, 0, 13, 19, 10, 19),
        (16, 1, 18, 3),
        (8, 8, 11, 11),
        (7, 17, 13, 12),
        (19, 8, 16, 11),
        (13, 6, 16, 13, 20, 17),
    ),
    "首": (
        (5, 0, 7, 4),
        (15, 0, 13, 4),
        (0, 4, 20, 4),
        (10, 4, 8, 7),
        (3, 20, 3, 7, 17, 7, 17, 20),
        (3, 11, 17, 11),
        (3, 15, 17, 15),
        (3, 19, 17, 19),
    ),
    "家": (
        *ROOF,
        (4, 7, 16, 7),
        (10, 7, 6, 10, 1, 12),
        (8, 9, 11, 12, 12, 16, 11, 19, 8, 19),
        (10, 11, 6, 14, 1, 16),
        (11, 14, 7, 17, 1, 20),
        (17, 9, 12, 13),
        (12, 12, 16, 17, 20, 19),
    ),
    "用": (
        (0, 20, 2, 15, 2.5, 2, 18, 2, 18, 19, 15, 19),
        (2, 7.5, 18, 7.5),
        (2, 13, 18, 13),
        (10, 2, 10, 19),
    ),
    "华": (
        (8, 0, 5, 4, 0, 7),
        (5, 4, 5, 11),
        (18, 2, 13, 5, 7, 7),
        (11, 0, 11, 9, 12, 10, 18, 10, 19, 7),
        (0, 14, 20, 14),
        (10, 11, 10, 20),
    ),
    "语": (
        *SPEECH,
        (7, 2, 19, 2),
        (12, 2, 10, 10),
        (8, 6, 17, 6, 17, 10),
        (6, 10, 20, 10),
        (9, 20, 9, 13, 18, 13, 18, 20),
        (9, 19, 18, 19),
    ),
    "制": (
        (3, 1, 1, 6),
        (2, 4, 12, 4),
        (0, 8, 13, 8),
        (7, 0, 7, 20),
        (2, 18, 2, 11.5, 12, 11.5, 12, 17, 10, 17),
        (15, 3, 15, 15),
        (19, 0, 19, 19, 16, 19),
    ),
    "作": (
        *PERSON,
        (11, 0, 9, 5, 6, 9),
        (10, 4, 20, 4),
        (12, 4, 12, 20),
        (12, 9, 19, 9),
        (12, 14, 19, 14),
    ),
    "的": (
        (5, 0, 3, 4),
        (1, 20, 1, 4, 8, 4, 8, 19),
        (1, 11, 8, 11),
        (1, 18, 8, 18),
        (13, 0, 11, 5, 9, 8),
        (12, 4, 19, 4, 18.5, 17, 17, 19, 13, 19),
        (12, 9, 15, 14),
    ),
    "体": (
        *PERSON,
        (7, 5, 20, 5),
        (13, 0, 13, 20),
        (12, 5, 10, 11, 6, 16),
        (14, 5, 16, 11, 20, 16),
        (9, 16, 17, 16),
    ),
    "排": (
        *HAND,
        (8, 4, 11, 4),
        (8, 9, 11, 9),
        (7, 15, 11, 14),
        (11, 0, 11, 13, 10, 17, 7, 20),
        (15, 0, 15, 20),
        (15, 4, 20, 4),
        (15, 9, 20, 9),
        (15, 15, 20, 15),
    ),
    "印": ((9, 1, 2, 3, 2, 17, 9, 15), (2, 9, 9, 9), (11, 20, 11, 3, 19, 3, 19, 15, 15, 15)),
    "主": ((8, 0, 12, 3), (1, 5, 19, 5), (10, 5, 10, 19), (3, 12, 17, 12), (0, 19, 20, 19)),
    "题": (
        (2, 8, 2, 1, 9, 1, 9, 8, 2, 8),
        (2, 4.5, 9, 4.5),
        (0, 11, 10, 11),
        (6, 11, 6, 18),
        (6, 14, 10, 14),
        (3, 13, 2, 17, 0, 20),
        (2, 15, 6, 18, 10, 19, 20, 19),
        (11, 1, 20, 1),
        (16, 1, 15, 5),
        (12, 13, 12, 5, 19, 5, 19, 13),
        (15.5, 7, 15.5, 12, 14, 15, 11, 17),
        (16, 14, 20, 17),
    ),
    "节": (
        (0, 4, 20, 4),
        (6, 0, 6, 7),
        (14, 0, 14, 7),
        (2, 10, 17, 10, 17, 16, 13, 16),
        (9, 10, 9, 20),
    ),
    "目": ((3, 20, 3, 1, 17, 1, 17, 20), (3, 7, 17, 7), (3, 13, 17, 13), (3, 19, 17, 19)),
    "钱": (
        (4, 0, 2, 4, 0, 7),
        (3, 3, 8, 3),
        (2, 7, 8, 7),
        (0, 12, 8, 12),
        (5, 7, 5, 19, 9, 16),
        (9, 6, 19, 4),
        (9, 11, 20, 9),
        (15, 0, 17, 2),
        (12, 0, 13, 10, 15, 16, 18, 19, 20, 16),
        (18, 11, 15, 15, 9, 20),
    ),
    "争": (
        (7, 0, 1, 6),
        (5, 2, 15, 2, 11, 6),
        (4, 6, 17, 6, 17, 15),
        (0, 10, 20, 10),
        (3, 14, 17, 14),
        (10, 6, 10, 19, 6, 19),
    ),
    "予": ((3, 2, 17, 2, 10, 8), (6, 5, 11, 9), (0, 9, 19, 9, 15, 14), (10, 9, 10, 19, 6, 19)),
    "「": ((19, 1, 12, 1, 12, 13),),
    "阿": (
        (1, 20, 1, 2, 7, 2, 4, 8, 7, 12, 7, 15, 4, 16),
        (8, 2, 20, 2),
        (9, 16, 9, 6, 14, 6, 14, 14, 9, 14),
        (18, 2, 18, 19, 14, 19),
    ),
    "文": (
        (9, 0, 11, 4),
        (0, 5, 20, 5),
        (15, 5, 12, 12, 7, 17, 0, 20),
        (5, 5, 8, 12, 13, 17, 20, 20),
    ),
    "还": (
        (1, 1, 5, 5),
        (0, 9, 4, 9, 4, 17, 0, 20),
        (4, 17, 8, 19, 20, 19),
        (7, 2, 20, 2),
        (15, 2, 12, 8, 6, 13),
        (13, 7, 13, 17),
        (15, 8, 20, 13),
    ),
    "是": (
        (3, 8, 3, 1, 17, 1, 17, 8, 3, 8),
        (3, 4.5, 17, 4.5),
        (0, 11, 20, 11),
        (10, 11, 10, 18),
        (10, 15, 17, 15),
        (5, 13, 3, 17, 0, 20),
        (4, 15, 8, 18, 13, 19, 20, 19),
    ),
    "真": (
        (1, 2, 19, 2),
        (10, 0, 9, 5),
        (4, 15, 4, 5, 16, 5, 16, 15),
        (4, 8, 16, 8),
        (4, 11.5, 16, 11.5),
        (0, 15, 20, 15),
        (8, 16, 2, 20),
        (12, 16, 18, 20),
    ),
    "爱": (
        (17, 0, 10, 1, 2, 2),
        (4, 3, 6, 7),
        (9, 3, 11, 7),
        (17, 2, 14, 7),
        (1, 10, 1, 7, 19, 7, 19, 10),
        (3, 10, 17, 10),
        (8, 8, 6, 14, 1, 19),
        (7, 13, 16, 13, 13, 17, 6, 20),
        (8, 13, 13, 18, 20, 20),
    ),
    "」": ((1, 19, 8, 19, 8, 7),),
}


def lettering(
    d: Drawing,
    value: str,
    x: int,
    y: int,
    step: int,
    unit: int,
    weight: int,
    color: int = INK,
    *,
    hole: bool = False,
) -> None:
    for ch in value:
        paths = LETTERING[ch]
        if hole:
            # Overlapping counters fill back in under TrueType's nonzero winding
            # rule. Merge the strokes first, retaining the enclosed islands.
            scale, pad = 16, 2
            side = (20 + 2 * pad) * scale + 1
            mask = np.zeros((side, side), np.uint8)
            lines = [
                ((np.array(path).reshape(-1, 2) + pad) * scale).astype(np.int32) for path in paths
            ]
            cv2.polylines(mask, lines, False, 255, round(weight * scale / unit))
            loops, tree = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
            for loop, parent in zip(loops, tree[0, :, 3], strict=True):
                outline = cv2.approxPolyDP(loop, 3, True).reshape(-1, 2)
                if len(outline) >= 3:
                    d.polygon(
                        [(x + a, y + b) for a, b in (outline / scale - pad) * unit],
                        color,
                        hole=bool(parent < 0),
                    )
        else:
            for path in paths:
                points = [
                    (x + a * unit, y + b * unit) for a, b in zip(path[::2], path[1::2], strict=True)
                ]
                d.line(points, weight, color)
        x += step


def anyway(d: Drawing) -> None:
    red = Brand.ANYWAY.ink(d)
    ANYWAY.draw(d, 3150, 5260, 5000)
    d.text("Anyway", 6130, 3190, 1160, bold=True)
    d.dot(10600, 3890, 118, red)
    d.text("FM", 10820, 3190, 1160, bold=True)
    lettering(d, "设计网摘", 6160, 4660, 866, 38, 55)
    d.text("&", 9740, 4780, 765, bold=True)
    lettering(d, "播客", 10490, 4660, 866, 38, 55)
    d.text("JJ Ying & Leon Gao", 6200, 5910, 535)
    d.text("SINCE 2015", 6190, 6970, 444, MUTED)
    for x in range(9190, 12110, 155):
        d.dot(x, 7120, 29, MUTED)

    d.dot(1310, 9210, 660, red)
    d.path("M0 0 V650 L470 325 Z", 1150, 8885, 1, red, ((WHITE, "M-20 -45 H500 V695 H-20 Z"),))
    heights = "23642489735632423586324532574369764235424795364523"
    for i, h in enumerate(map(int, heights)):
        d.box(2480 + 170 * i, 9210 - h * 59, 93, h * 118, red if i < 17 else MUTED, radius=46)
    for i, h in enumerate((230, 130, 290)):
        x = 11310 + i * 275
        d.box(x, 8750, 58, 920)
        d.box(x - 93, 8800 + h * 2, 244, 110, radius=55)
    d.box(640, 10295, 11520, 37, MUTED)
    d.text("Podcast", 810, 10835, 536, red, bold=True)
    d.box(810, 11380, 2250, 71, red)
    d.text("Anyway.Now", 4430, 10835, 536, bold=True)
    d.text("About", 9450, 10835, 536, bold=True)
    d.line([(11460, 11190), (11800, 10850)], 53, INK)
    d.line([(11530, 10850), (11800, 10850), (11800, 11120)], 53, INK)


def thetype(d: Drawing) -> None:
    black = Brand.TYPE_BLACK.ink(d)
    yellow = Brand.TYPE_YELLOW.ink(d)
    ink = Brand.TYPE_INK.ink(d)
    muted = Brand.TYPE_MUTED.ink(d)
    panel = Brand.TYPE_PANEL.ink(d)
    chip = Brand.TYPE_CHIP.ink(d)

    # The colored paper and fills sit behind the outlines, so the header
    # and controls retain their borders and counters in monochrome.
    d.box(130, 2172, 12540, 9653, Brand.TYPE_PAPER.ink(d), behind=black)
    d.box(1645, 2645, 2735, 810, yellow, radius=180, behind=black)
    THE_TYPE_MARK.draw(d, 1050, 3050, 850)
    d.box(1625, 2625, 2775, 850, yellow, radius=200, stroke=35)
    d.text("The", 1770, 2820, 570, black, bold=True, width=0.97)
    d.text("Type", 2910, 2820, 570, black, bold=True, width=0.97)

    d.box(7400, 2625, 2550, 850, panel, radius=200, behind=black)
    d.box(10200, 2625, 850, 850, panel, radius=200, behind=black)
    d.box(8430, 2830, 500, 460, ink, behind=black)
    d.box(8300, 2710, 750, 680, chip, radius=160)
    lettering(d, "繁", 7710, 2890, 375, 16, 22, muted)
    lettering(d, "简", 8515, 2890, 375, 16, 28, chip, hole=True)
    d.text("EN", 9480, 2925, 360, muted, center=True)
    d.box(10400, 2850, 450, 425, ink, radius=74, stroke=45)
    d.path("M0 0 Q0 6 6 6 Q12 6 12 0 H9 Q9 3 6 3 Q3 3 3 0 Z", 10535, 2950, 15, ink)
    for y in (2875, 3050, 3225):
        d.box(11550, y - 26, 600, 52, ink)
    lettering(d, "字谈字畅", 675, 4150, 825, 35, 86, ink)

    d.box(625, 5275, 11550, 4600, black, radius=225)
    TYPECHAT.draw(d, 3486, 6956, 5572)
    lettering(d, "全球首家用华语制作的", 6590, 6330, 500, 21, 45, black, hole=True)
    lettering(d, "字体排印主题播客节目", 6590, 7155, 500, 21, 45, black, hole=True)
    d.text("Eric Liu &", 6550, 8415, 495, black, width=0.81, bold=True, hole=True)
    lettering(d, "钱争予", 9110, 8390, 490, 21, 43, black, hole=True)

    d.dot(1200, 10850, 535, yellow, behind=black)
    d.polygon([(1060, 10600), (1475, 10850), (1060, 11100)], black)
    d.dot(1200, 10850, 550, yellow, stroke=35)
    d.text("297:", 2110, 10660, 540, ink, bold=True, width=0.88)
    lettering(d, "「阿文还是真爱」", 3090, 10623, 535, 23, 48, ink)
    d.text("1:54:26", 9280, 10710, 440, Brand.TYPE_TIME.ink(d), width=0.86)
    for x in (11575, 11775, 11975):
        d.dot(x, 10875, 58, ink)


def help_page(d: Drawing) -> None:
    d.label("WEB GUIDE", 705, 2720, 90, center=False)
    domains = (site.paths[0].ljust(13) for site in SITES.values() if "/" not in site.paths[0])
    rows = (
        ("Sites", *("".join(row) for row in batched(domains, 3, strict=False))),
        ("Local", "file://name   <p>Hi</p>   html:Hello", "about:blank   about:help   about:os"),
        ("HTML", "h1 h2 p div br hr li b strong a", "code mark button input"),
        ("HTTP", "200  301  302  400  403  404  418"),
    )
    y = 3760
    for row in rows:
        d.box(675, y, 11450, 38, MUTED)
        d.text(row[0], 720, y + 308, 505, LINK, bold=True)
        for value in row[1:]:
            d.text(value, 2720, y + 355, 414, max_width=9320)
            y += 650
        y += 360
    d.text("Tip  Try chrome teapot", 720, 11070, 440, PURPLE, bold=True)


def system(d: Drawing) -> None:
    d.box(960, 3350, 10880, 7100, MUTED, radius=350, stroke=50)
    d.box(1650, 4140, 1810, 1810, LINK, radius=263, stroke=78)
    d.label("OS", 2555, 4650, 112, LINK, center=True)
    d.text("OpenType OS", 4040, 4280, 934, bold=True)
    d.text("Built-in web browser", 4050, 5360, 475, MUTED)
    d.box(1670, 6660, 9450, 39, MUTED)
    for i, (label, value) in enumerate(
        (
            ("Renderer", "GSUB + GPOS"),
            ("Viewport", "32 x 10 cells"),
            ("Input", "96 ASCII bytes"),
            ("Network", "Offline"),
        )
    ):
        d.text(label, 1710, 7210 + i * 741, 523, bold=True)
        d.text(value, 5640, 7210 + i * 741, 523, POSITIVE if i == 3 else LINK)


class Site(NamedTuple):
    title: str
    paths: tuple[str, ...]
    draw: Callable[[Drawing], None]
    icon: Logo
    opaque: bool = False


# The route, tab, help entry and page all use the same registration.
SITES = {
    site.title.replace(" ", "").lower(): site
    for site in (
        Site("Google", ("google.com",), google, GOOGLE_ICON),
        Site("GitHub", ("github.com", "github.com/stone-zeng/opentype-os"), github, GITHUB),
        Site("Wikipedia", ("wikipedia.org", "wiki.org"), wikipedia, WIKI_ICON),
        Site("Example", ("example.com",), example, EXAMPLE_ICON),
        Site("DeepSeek", ("deepseek.com", "chat.deepseek.com"), deepseek, DEEPSEEK),
        Site("YouTube", ("youtube.com", "youtu.be"), youtube, YOUTUBE),
        Site("X", ("x.com",), timeline, X),
        Site("X Post", (X_POST,), post, X),
        Site("ChatGPT", ("chatgpt.com",), chatgpt, CHATGPT),
        Site("Anyway.FM", ("anyway.fm",), anyway, ANYWAY_ICON),
        Site(
            "The Type", ("thetype.com", "thetype.com/typechat"), thetype, THE_TYPE_ICON, opaque=True
        ),
    )
}


def install(d: Drawing) -> dict[str, list[str]]:
    result = {}
    for name, site in SITES.items():
        # Share the same glyph per ink for the tab icon and the page.
        site.draw(d)
        site.icon.draw(d, 2305, 685, 430)
        save = d.save_layered if site.opaque else d.save
        result[name] = save("page." + name)
    for name, draw in (("help", help_page), ("os", system)):
        draw(d)
        result[name] = d.save("page." + name)
    return result
