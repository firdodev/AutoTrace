"""Virtual-key helpers: display names and classification."""

from __future__ import annotations

from common.winapi import user32

VK_PACKET = 0xE7
VK_PROCESSKEY = 0xE5
IGNORED_VKS = frozenset({VK_PACKET, VK_PROCESSKEY, 0xFF})

MODIFIER_VKS = frozenset({0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C})

# keys that Windows reports with the "extended" flag
EXTENDED_VKS = frozenset({
    0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28,  # PgUp PgDn End Home arrows
    0x2C, 0x2D, 0x2E, 0x5B, 0x5C, 0x5D, 0x6F, 0x90, 0xA3, 0xA5,
})

_NAMES = {
    0x01: "Mouse L", 0x08: "Backspace", 0x09: "Tab", 0x0D: "Enter", 0x10: "Shift", 0x11: "Ctrl",
    0x12: "Alt", 0x13: "Pause", 0x14: "Caps Lock", 0x1B: "Esc", 0x20: "Space",
    0x21: "Page Up", 0x22: "Page Down", 0x23: "End", 0x24: "Home",
    0x25: "Left", 0x26: "Up", 0x27: "Right", 0x28: "Down",
    0x2C: "Print Screen", 0x2D: "Insert", 0x2E: "Delete",
    0x5B: "Win", 0x5C: "Win (R)", 0x5D: "Menu",
    0x6A: "Num *", 0x6B: "Num +", 0x6C: "Num Sep", 0x6D: "Num -", 0x6E: "Num .", 0x6F: "Num /",
    0x90: "Num Lock", 0x91: "Scroll Lock",
    0xA0: "Shift (L)", 0xA1: "Shift (R)", 0xA2: "Ctrl (L)", 0xA3: "Ctrl (R)",
    0xA4: "Alt (L)", 0xA5: "Alt (R)",
    0xA6: "Browser Back", 0xA7: "Browser Forward", 0xA8: "Browser Refresh", 0xAC: "Browser Home",
    0xAD: "Volume Mute", 0xAE: "Volume Down", 0xAF: "Volume Up",
    0xB0: "Next Track", 0xB1: "Prev Track", 0xB2: "Stop Media", 0xB3: "Play/Pause",
}


def key_name(vk: int, ext: bool = False) -> str:
    """Human-readable name for a virtual-key code (no ToUnicode: never disturbs dead keys)."""
    if vk == 0x0D and ext:
        return "Num Enter"
    if vk in _NAMES:
        return _NAMES[vk]
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        return chr(vk)
    if 0x60 <= vk <= 0x69:
        return f"Num {vk - 0x60}"
    if 0x70 <= vk <= 0x87:
        return f"F{vk - 0x6F}"
    ch = user32.MapVirtualKeyW(vk, 2) & 0x7FFF  # MAPVK_VK_TO_CHAR
    if ch and chr(ch).isprintable():
        return chr(ch).upper()
    return f"Key 0x{vk:02X}"


def is_modifier(vk: int) -> bool:
    return vk in MODIFIER_VKS
