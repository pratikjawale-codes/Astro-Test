"""ASTRO-TEST High-Resolution Icon and Logo Generator.

Generates official application branding assets:
- assets/astro_test_icon.ico (Windows multi-resolution icon: 256, 128, 64, 48, 32, 16)
- assets/astro_test_icon.png (512x512 master app icon)
- assets/astro_test_logo.png (512x128 header/banner logo)
- assets/astro_test_icon.svg (Scalable vector master icon)
"""

import math
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont


def create_master_icon(size: int = 512) -> Image.Image:
    """Generates the master square aerospace insignia icon."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    center = size / 2.0
    radius = size * 0.44

    # 1. Dark Aerospace Shield Background (Rounded Squircle)
    margin = size * 0.04
    rect = [margin, margin, size - margin, size - margin]
    corner_radius = size * 0.22
    
    # Outer Amber Glow / Border
    draw.rounded_rectangle(rect, radius=corner_radius, fill=(12, 13, 15, 255), outline=(255, 184, 41, 230), width=int(size * 0.025))

    # Inner subtle grid lines
    grid_color = (255, 255, 255, 16)
    for i in range(1, 4):
        offset = size * 0.25 * i
        draw.line([(margin, offset), (size - margin, offset)], fill=grid_color, width=1)
        draw.line([(offset, margin), (offset, size - margin)], fill=grid_color, width=1)

    # 2. Orbital Signal Rings (Cyan Telemetry Ring & Amber Exhaust Arc)
    # Cyan Ring (Telemetry Wave)
    bbox_cyan = [center - radius * 0.78, center - radius * 0.45, center + radius * 0.78, center + radius * 0.45]
    draw.arc(bbox_cyan, start=190, end=350, fill=(56, 189, 248, 180), width=int(size * 0.022))

    # 3. Stylized Rocket Delta-Wing / Propulsion Thrust Vector
    # Coordinates for aerospace delta craft:
    tip_y = center - radius * 0.72
    left_x = center - radius * 0.52
    left_y = center + radius * 0.48
    notch_y = center + radius * 0.28
    right_x = center + radius * 0.52
    right_y = center + radius * 0.48

    delta_points = [
        (center, tip_y),                    # Nose tip
        (center + radius * 0.12, center - radius * 0.15),
        (right_x, right_y),                 # Right wing tip
        (center + radius * 0.24, notch_y),  # Right inner wing
        (center, center + radius * 0.40),   # Engine nozzle center
        (center - radius * 0.24, notch_y),  # Left inner wing
        (left_x, left_y),                   # Left wing tip
        (center - radius * 0.12, center - radius * 0.15),
    ]

    # Draw dark body with golden outline
    draw.polygon(delta_points, fill=(24, 25, 28, 255), outline=(255, 184, 41, 255))

    # Center Spine
    draw.line([(center, tip_y), (center, center + radius * 0.38)], fill=(255, 184, 41, 255), width=int(size * 0.02))

    # 4. Thrust Plume / Hot-Fire Exhaust (AstroBase Amber Flame)
    plume_top_y = center + radius * 0.40
    plume_points = [
        (center - radius * 0.15, plume_top_y),
        (center + radius * 0.15, plume_top_y),
        (center + radius * 0.08, center + radius * 0.70),
        (center, center + radius * 0.88),  # Flame tail
        (center - radius * 0.08, center + radius * 0.70),
    ]
    draw.polygon(plume_points, fill=(255, 184, 41, 230), outline=(217, 119, 6, 255))

    # Inner core hot plasma (white/amber)
    inner_flame = [
        (center - radius * 0.06, plume_top_y + 2),
        (center + radius * 0.06, plume_top_y + 2),
        (center, center + radius * 0.65),
    ]
    draw.polygon(inner_flame, fill=(255, 255, 255, 240))

    # 5. Telemetry Pulse Sensor Node (Central Beacon)
    beacon_center = center
    beacon_y = center - radius * 0.05
    beacon_r = size * 0.04
    draw.ellipse(
        [beacon_center - beacon_r, beacon_y - beacon_r, beacon_center + beacon_r, beacon_y + beacon_r],
        fill=(56, 189, 248, 255),  # Cyan Sensor Beacon
        outline=(255, 255, 255, 255),
        width=int(size * 0.012),
    )

    # Crosshair ticks on beacon
    tick_len = size * 0.03
    draw.line([(beacon_center - beacon_r - tick_len, beacon_y), (beacon_center - beacon_r, beacon_y)], fill=(56, 189, 248, 255), width=2)
    draw.line([(beacon_center + beacon_r, beacon_y), (beacon_center + beacon_r + tick_len, beacon_y)], fill=(56, 189, 248, 255), width=2)

    return img


def create_banner_logo(icon_img: Image.Image, width: int = 512, height: int = 120) -> Image.Image:
    """Generates the horizontal brand banner logo for sidebars and headers."""
    banner = Image.new("RGBA", (width, height), (0, 0, 0, 0))

    # Resize master icon to fit banner height
    icon_size = int(height * 0.80)
    resized_icon = icon_img.resize((icon_size, icon_size), Image.Resampling.LANCZOS)
    icon_y = int((height - icon_size) / 2)
    banner.paste(resized_icon, (16, icon_y), resized_icon)

    draw = ImageDraw.Draw(banner)

    # Primary Title: ASTRO-TEST
    text_x = 16 + icon_size + 16
    title_y = int(height * 0.22)

    try:
        # Try finding system font
        font_title = ImageFont.truetype("arialbd.ttf", 34)
        font_sub = ImageFont.truetype("consola.ttf", 12)
    except Exception:
        font_title = ImageFont.load_default()
        font_sub = ImageFont.load_default()

    draw.text((text_x, title_y), "ASTRO", fill=(255, 255, 255, 255), font=font_title)
    
    # Calculate offset for "-TEST"
    try:
        bbox_astro = font_title.getbbox("ASTRO")
        w_astro = bbox_astro[2] - bbox_astro[0]
    except Exception:
        w_astro = 120

    draw.text((text_x + w_astro + 8, title_y), "-TEST", fill=(255, 184, 41, 255), font=font_title)

    # Subtitle: PROPULSION TELEMETRY SUITE
    sub_y = title_y + 40
    draw.text((text_x, sub_y), "PROPULSION TELEMETRY & DAQ WORKSTATION", fill=(137, 137, 137, 255), font=font_sub)

    # Small status indicator
    dot_y = sub_y + 20
    draw.ellipse([text_x, dot_y, text_x + 6, dot_y + 6], fill=(16, 185, 129, 255))
    draw.text((text_x + 12, dot_y - 2), "MISSION HARDENED DAQ SYSTEM", fill=(16, 185, 129, 220), font=font_sub)

    return banner


def main() -> None:
    assets_dir = Path("assets").resolve()
    assets_dir.mkdir(parents=True, exist_ok=True)

    print(f"Generating ASTRO-TEST application branding assets in {assets_dir}...")

    # 1. Master Icon (512x512)
    master_icon = create_master_icon(512)
    icon_png_path = assets_dir / "astro_test_icon.png"
    master_icon.save(icon_png_path, "PNG")
    print(f" -> Generated: {icon_png_path.name} (512x512 PNG)")

    # 2. Windows Multi-Resolution .ICO (256, 128, 64, 48, 32, 16)
    ico_path = assets_dir / "astro_test_icon.ico"
    master_icon.save(
        ico_path,
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
    )
    print(f" -> Generated: {ico_path.name} (Multi-Resolution Windows ICO)")

    # 3. Horizontal Banner Logo
    banner_logo = create_banner_logo(master_icon, width=520, height=110)
    logo_png_path = assets_dir / "astro_test_logo.png"
    banner_logo.save(logo_png_path, "PNG")
    print(f" -> Generated: {logo_png_path.name} (Banner Logo PNG)")

    print("Branding asset generation complete.")


if __name__ == "__main__":
    main()
