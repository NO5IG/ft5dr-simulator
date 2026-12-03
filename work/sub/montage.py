import sys
from PIL import Image, ImageDraw
files=sys.argv[2:]
cols=3
rows=(len(files)+cols-1)//cols
im=Image.new('RGB',(cols*324,rows*256),(40,40,40))
d=ImageDraw.Draw(im)
for i,f in enumerate(files):
    x,y=(i%cols)*324,(i//cols)*256
    im.paste(Image.open(f),(x+2,y+14))
    d.text((x+4,y+1),f.split('/')[-1],fill=(255,255,0))
im.save(sys.argv[1])
