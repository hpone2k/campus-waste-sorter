"""Draw the routing confusion matrix, counting frames that produced no single bin."""
import csv
import argparse
from pathlib import Path
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
import numpy as np
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("results", nargs="?", type=Path, default=Path(__file__).resolve().parent/"results")
base = parser.parse_args().results
cats=['Paper','Can','Plastic','General waste']
grid=np.zeros((4,5),dtype=int)
for r in csv.DictReader((base/'balanced.csv').open(encoding='utf8')):
    col=cats.index(r['predicted']) if r['predicted'] in cats else 4
    grid[cats.index(r['expected']),col]+=1
assert (grid.sum(axis=1)==100).all()
fig,ax=plt.subplots(figsize=(7.7,4.6),layout='constrained')
ax.imshow(grid,cmap=LinearSegmentedColormap.from_list('waste',['#f4f6ee','#a4c9af','#2e6550','#153b2b']),vmin=0,vmax=100,aspect='auto')
for (y,x),n in np.ndenumerate(grid):ax.text(x,y,str(n),ha='center',va='center',fontsize=15,color='white' if n>=61 else '#213b30')
ax.set_xticks(range(5),['Paper','Metal can','Plastic','General waste','No single bin'])
ax.set_yticks(range(4),['Paper','Metal can','Plastic','General waste'])
ax.set_xlabel('Dashboard decision');ax.set_ylabel('Actual material')
ax.set_title('Routing on 100 held-out photos per category',loc='left',fontweight='bold')
ax.tick_params(length=0,pad=8)
for a in ax.spines.values():a.set_visible(False)
fig.savefig(base/'confusion.png',dpi=160,bbox_inches='tight')
