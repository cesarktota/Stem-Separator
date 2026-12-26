import customtkinter as ctk
from PIL import Image
import time, threading

root = ctk.CTk()
root.geometry("800x600")
sf = ctk.CTkScrollableFrame(root)
sf.pack(fill="both", expand=True)

img = Image.new("RGB", (300, 300), (200, 60, 60))
cimg = ctk.CTkImage(light_image=img, dark_image=img, size=(700, 500))
lbl = ctk.CTkLabel(sf, image=cimg, text="", fg_color="transparent", width=700, height=500)
lbl.place(x=0, y=0)

for i in range(4):
    f = ctk.CTkFrame(sf, fg_color="transparent")
    f.grid(sticky="ew", padx=4, pady=4)
    ctk.CTkLabel(f, text=f"stem {i}").grid(row=0, column=0, padx=8, pady=8)

def shot():
    time.sleep(1.0)
    from PIL import ImageGrab
    root.update_idletasks()
    x, y = root.winfo_rootx(), root.winfo_rooty()
    ImageGrab.grab(bbox=(x, y, x+root.winfo_width(), y+root.winfo_height())).save("_teste_ui/tela_min.png")
    root.destroy()
threading.Thread(target=shot, daemon=True).start()
root.mainloop()
