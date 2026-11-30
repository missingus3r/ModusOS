import sys; from PIL import Image
ims=[Image.open(f).resize((800,500)) for f in sys.argv[2:]]
c=Image.new('RGB',(800*min(2,len(ims)),500*((len(ims)+1)//2)))
for i,m in enumerate(ims): c.paste(m,(800*(i%2),500*(i//2)))
c.save(sys.argv[1])
