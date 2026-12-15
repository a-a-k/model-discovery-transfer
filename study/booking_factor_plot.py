"""Paired loss counts on a common scale for the four application settings."""
from html import escape
from .booking_factor import ARMS


def render(data,short):
    out=['<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="718" viewBox="0 0 1000 718" role="img">',
         '<title>Lost bookings by client connection timeout and withdrawal timing</title>',
         '<rect width="1000" height="718" fill="#ffffff"/>',
         '<g font-family="DejaVu Sans,Arial,sans-serif" fill="#183251">']
    def label(x,y,value,size=14,weight=400,anchor="start",color="#183251"):
        out.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}" fill="{color}">{escape(str(value))}</text>')
    label(30,36,"Bookings without timely confirmation or a correct order",24,700)
    label(30,65,"Each row shows four fresh deployments with 115 bookings each after one Order replica was removed.",15)
    label(30,91,f"Columns identify which clients use {short} ms. Every other client in the comparison uses 2,000 ms.",15)
    for i,(name,arm) in enumerate(zip(("Neither","Security only","Preserve only","Both"),ARMS)):
        label(210+i*220,128,name,16,700,"middle")
    for phase,top in (("early",162),("late",408)):
        label(30,top,phase.capitalize()+" refresh",16,700)
        for n in range(1,7):
            y=top+31*n
            label(30,y,f"Set {n}")
            for i,arm in enumerate(ARMS):
                r=data.get((phase,str(n),arm))
                x=119+i*220
                if not r:
                    label(x,y,"No measurement",13,color="#894128")
                    continue
                lost=r["post_lost"]
                color="#984b31" if i==0 else "#1a657d" if i==3 else "#617791"
                out.append(f'<rect x="{x}" y="{y-13}" width="138" height="15" rx="2" fill="#edf1f5"/>')
                out.append(f'<rect x="{x}" y="{y-13}" width="{lost*1.2:.1f}" height="15" rx="2" fill="{color}"/>')
                value=str(lost)+("" if r["checks_ok"] else "*")
                label(x+183,y,value,14,600,"end")
    label(30,643,"Each bar runs from 0 to 115. An asterisk marks a deployment that failed a timing, control or integrity check.",13)
    label(30,671,"The primary test compares the two outer columns after subtracting control losses. Middle columns are descriptive.",13)
    label(30,697,"See phases.csv for the full decision and settings.csv for SQL and search outcomes.",13)
    out.append("</g></svg>")
    return "\n".join(out)+"\n"
