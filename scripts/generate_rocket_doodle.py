import math
from pathlib import Path
from PIL import Image, ImageDraw

def create_rocket_doodle(output_path: Path, size: int = 512) -> None:
    """
    Renders an elegant, modern aerospace rocket doodle with transparent background,
    sleek line art, thruster plume, and cockpit window in the AstroBase theme.
    """
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Rocket pointing towards upper-right (45 degrees) or horizontally to the right
    # Horizontal pointing right (0 degrees) is perfect for a progress bar moving left-to-right!
    cx = size / 2
    cy = size / 2

    # Horizontal rocket pointing right:
    # Nose cone at right (x ~ 420), engine at left (x ~ 140), thruster flame at far left (x ~ 40)
    
    # 1. Thruster Exhaust Flames (Layered glowing plume)
    # Outer orange/amber flame
    flame_outer = [
        (140, cy - 25),
        (80, cy - 35),
        (30, cy),
        (80, cy + 35),
        (140, cy + 25),
    ]
    draw.polygon(flame_outer, fill=(255, 120, 30, 200), outline=(255, 184, 41, 255), width=4)

    # Inner bright yellow/white core flame
    flame_inner = [
        (140, cy - 14),
        (100, cy - 18),
        (65, cy),
        (100, cy + 18),
        (140, cy + 14),
    ]
    draw.polygon(flame_inner, fill=(255, 240, 150, 255), outline=(255, 255, 255, 255), width=3)

    # 2. Engine Nozzle (Dark Slate / Amber rim)
    nozzle = [
        (140, cy - 28),
        (170, cy - 22),
        (170, cy + 22),
        (140, cy + 28),
    ]
    draw.polygon(nozzle, fill=(45, 55, 72, 255), outline=(255, 184, 41, 255), width=4)

    # 3. Main Rocket Body (Aerodynamic fuselage)
    # Cylindrical section with curved nose cone
    fuselage = [
        (170, cy - 40),
        (310, cy - 40),
        (390, cy - 22),
        (440, cy),       # Nose tip
        (390, cy + 22),
        (310, cy + 40),
        (170, cy + 40),
    ]
    draw.polygon(fuselage, fill=(26, 36, 56, 255), outline=(248, 250, 252, 255), width=6)

    # 4. Upper & Lower Aerodynamic Fins
    # Top Fin
    top_fin = [
        (170, cy - 38),
        (140, cy - 85),
        (220, cy - 65),
        (240, cy - 40),
    ]
    draw.polygon(top_fin, fill=(255, 184, 41, 255), outline=(248, 250, 252, 255), width=5)

    # Bottom Fin
    bottom_fin = [
        (170, cy + 38),
        (140, cy + 85),
        (220, cy + 65),
        (240, cy + 40),
    ]
    draw.polygon(bottom_fin, fill=(255, 184, 41, 255), outline=(248, 250, 252, 255), width=5)

    # Center Dorsal Fin / Accent Ridge
    draw.line([(190, cy), (330, cy)], fill=(255, 184, 41, 200), width=4)

    # 5. Nose Cone Cap Accent (AstroBase Amber)
    nose_cap = [
        (390, cy - 22),
        (440, cy),
        (390, cy + 22),
    ]
    draw.polygon(nose_cap, fill=(255, 184, 41, 255), outline=(248, 250, 252, 255), width=5)

    # 6. Cockpit Porthole / Command Module Window (Cyan glow)
    win_cx, win_cy, win_r = 310, cy, 22
    draw.ellipse(
        [win_cx - win_r, win_cy - win_r, win_cx + win_r, win_cy + win_r],
        fill=(56, 189, 248, 255),
        outline=(248, 250, 252, 255),
        width=5
    )
    # Window glare highlight
    draw.ellipse(
        [win_cx - win_r + 6, win_cy - win_r + 5, win_cx - win_r + 14, win_cy - win_r + 13],
        fill=(255, 255, 255, 220)
    )

    # 7. Speed / Trail Accent Motion Lines
    draw.line([(60, cy - 50), (120, cy - 50)], fill=(56, 189, 248, 160), width=3)
    draw.line([(40, cy + 50), (110, cy + 50)], fill=(56, 189, 248, 160), width=3)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(output_path), "PNG")
    print(f"[SUCCESS] Created Rocket Doodle at: {output_path}")

if __name__ == "__main__":
    out = Path("assets/rocket_doodle.png")
    create_rocket_doodle(out)
