from PIL import Image, ImageDraw

image = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
draw = ImageDraw.Draw(image)
draw.rounded_rectangle((8, 8, 248, 248), radius=56, fill="#14161c")
draw.polygon(
    [(52, 68), (94, 68), (128, 150), (162, 68), (204, 68), (146, 196), (110, 196)],
    fill="#7c5cff",
)
image.save("icon.ico", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
