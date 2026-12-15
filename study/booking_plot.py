"""Render integer deployment contrasts without aggregating timing profiles."""
from html import escape


def render(rows, *, refresh=False):
    out=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 664" width="960" height="664" role="img">',
         '<title>Additional failed or late bookings per 115 attempts by deployment pair</title>',
         '<rect width="960" height="664" fill="#fff"/>',
         '<g font-family="DejaVu Sans,Arial,sans-serif" fill="#152a45">']
    def label(x,y,value,size=14,anchor="start",weight=400,color="#152a45"):
        out.append(f'<text x="{x}" y="{y}" font-weight="{weight}" font-size="{size}" fill="{color}" text-anchor="{anchor}">{escape(str(value))}</text>')
    def point(px,py,arm):
        if arm=="stock":
            out.append(f'<circle cx="{px}" cy="{py}" r="6" fill="#973d21"/>')
        else:
            out.append(f'<rect x="{px-5}" y="{py-5}" width="10" height="10" fill="#1265a2"/>')
    label(28,35,"Additional failed or late bookings per 115 attempts",23,weight=700)
    label(28,61,"Losses after one Order withdrawal minus losses in the intact window. Lower is better.",15)
    point(34,90,"stock")
    label(49,95,"Preserve list every 30 s" if refresh else "Original settings")
    point(228,90,"bounded")
    label(244,95,"Preserve list every 2 s" if refresh else "2 s connect timeout")
    label(470,95,"Each row compares two fresh deployments.",color="#495b72")
    values=[r[key] for r in rows if r["complete"] for key in ("stock_excess","bounded_excess")]
    for phase,top in (("early",130),("late",374)):
        label(28,top,phase.capitalize()+(" Security refresh" if refresh else " refresh"),16,weight=700)
        for col,title in ((699,"30 s" if refresh else "Original"),(785,"2 s" if refresh else "2 s limit"),(882,"Checks")):
            label(col,top,title,13,anchor="middle",weight=700)
        items=[r for r in rows if r["phase"]==phase]
        ticks=[-25,0,25,50,75,100,115]
        if any(r["complete"] and min(r["stock_excess"],r["bounded_excess"]) < -25 for r in items):
            ticks=[-115,-75,-25,0,25,50,75,100,115]
        if refresh:
            step=next(s for s in (1,2,5,10,20,25) if max(map(abs,values),default=0)<=5*s)
            ticks=[s*step for s in range(-5 if min(values,default=0)<-step else -1,6)]
        def scale(v):
            return round(170+470*(v-ticks[0])/(ticks[-1]-ticks[0]),1)
        for tick in ticks:
            px=scale(tick)
            color="#68809b" if tick==0 else "#dce5ee"
            out.append(f'<path d="M{px} {top+10} v180" stroke="{color}"/>')
            label(px,top+207,tick,12,"middle",color="#465970")
        for r in items:
            y=top+24+30*(int(r["pair"])-1)
            label(28,y+5,"Pair "+r["pair"])
            if not r["complete"]:
                label(175,y+5,"Incomplete deployment pair",color="#78401b")
                continue
            a,b=r["stock_excess"],r["bounded_excess"]
            out.append(f'<path d="M{scale(a)} {y} H{scale(b)}" stroke="#99b2c7" stroke-width="3"/>')
            for arm,px,dy,value,col in (("stock",scale(a),-5,a,699),("bounded",scale(b),5,b,785)):
                point(px,y+(dy if abs(scale(a)-scale(b))<12 else 0),arm)
                label(col,y+5,value,14,"middle",600)
            label(882,y+5,"Pass" if r["comparable"] else "Flagged",13,"middle",
                  color="#425872" if r["comparable"] else "#973d21")
    label(28,619,"Checks cover both controls, actual timing, stable clients and SQL integrity. Flagged pairs stay in the analysis.",13)
    label(28,643,"The phase decision also checks searches and orders without timely confirmation. See phases.csv.",13)
    out.append('</g></svg>')
    return "\n".join(out)+"\n"
