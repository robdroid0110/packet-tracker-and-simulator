"""Original filled network diagram artwork, inspired by classic network symbols.

No extracted vendor artwork; static SVG geometry only. The classic variant
is used by the logical canvas, not the physical device or toolbar views.
"""
from pathlib import PurePosixPath

ART = {
 "router": '<path d="M7 20v23c0 9 50 9 50 0V20" fill="#347f99" stroke="#285b70"/><ellipse cx="32" cy="20" rx="25" ry="12" fill="#8fc3d2" stroke="#285b70"/><path d="M17 20h12m-5-4 5 4-5 4m23-4H35m5-4-5 4 5 4M32 9v8m-4-4 4 4 4-4m-4 18v-8m-4 4 4-4 4 4" fill="none" stroke="#fff" stroke-width="2.4" stroke-linejoin="round"/>',
 "switch": '<path d="M5 23 16 13h43L48 23Z" fill="#9dc7d6" stroke="#375e71"/><path d="M5 23h43v23H5Z" fill="#4589a3" stroke="#375e71"/><path d="M48 23 59 13v23L48 46Z" fill="#2e657f" stroke="#375e71"/><path d="M12 29h28m-6-4 6 4-6 4m6 7H12m6-4-6 4 6 4" fill="none" stroke="#f8fcff" stroke-width="2.4" stroke-linejoin="round"/>',
 "switch-l3": '<path d="M5 23 16 13h43L48 23Z" fill="#9dc7d6" stroke="#375e71"/><path d="M5 23h43v23H5Z" fill="#4589a3" stroke="#375e71"/><path d="M48 23 59 13v23L48 46Z" fill="#2e657f" stroke="#375e71"/><path d="M12 30h28m-6-4 6 4-6 4m6 6H12m6-4-6 4 6 4M25 17l6-3 6 3-6 3Z" fill="none" stroke="#fff" stroke-width="2" stroke-linejoin="round"/>',
 "pc": '<path d="M6 8h40v32H6Z" fill="#bccbd1" stroke="#536e7b" stroke-width="1.5"/><path d="M10 12h32v24H10Z" fill="#7db4cd" stroke="#536e7b"/><path d="M12 14h28L12 32Z" fill="#a8d4e2"/><path d="M22 40v7h-7v5h27v-5h-9v-7" fill="#a5b8c1" stroke="#536e7b"/><path d="M48 13h11v39H48Z" fill="#7599ac" stroke="#536e7b"/><path d="M50 18h7m-7 4h7" stroke="#e6eef1"/><circle cx="54" cy="46" r="1.8" fill="#c8efbe"/>',
 "laptop": '<path d="M12 7h40v32H12Z" fill="#a6bbc4" stroke="#506774" stroke-width="1.5"/><path d="M16 11h32v24H16Z" fill="#80b8d0" stroke="#506774"/><path d="m12 39-9 13h58l-9-13Z" fill="#c7d4d9" stroke="#506774"/><path d="M19 43h26m-28 3h30m-22 3h14" stroke="#6f8998"/>',
 "server": '<path d="M16 6h31l7 7v45H16Z" fill="#5c91ac" stroke="#3b6176" stroke-width="1.5"/><path d="M16 6h31l7 7H23Z" fill="#a0c5d4" stroke="#3b6176"/><path d="M16 6v52h7V13Z" fill="#39718d" stroke="#3b6176"/><path d="M28 18h20v5H28Zm0 9h20v5H28Zm0 9h20v5H28Z" fill="#d6e5e9" stroke="#3b6176"/><circle cx="45" cy="50" r="2.4" fill="#a8e3a2"/>',
 "cloud": '<path d="M13 46a10 10 0 0 1-2-20 14 14 0 0 1 25-12 12 12 0 0 1 16 12 10 10 0 0 1-1 20Z" fill="#b6d5df" stroke="#527f95" stroke-width="1.8"/>',
 "security": '<path d="m8 18 10-9h39L47 18Z" fill="#d4aba0" stroke="#85544d"/><path d="M8 18h39v34H8Z" fill="#b87666" stroke="#85544d"/><path d="m47 18 10-9v34l-10 9Z" fill="#92584e" stroke="#85544d"/><path d="M8 29h39M8 41h39M21 18v11m15 0v12M21 41v11" stroke="#eed7cb" stroke-width="1.6"/>',
 "hub": '<path d="M6 25 16 16h42L48 25Z" fill="#a1c5d1" stroke="#446a7b"/><path d="M6 25h42v18H6Z" fill="#5188a1" stroke="#446a7b"/><path d="M48 25 58 16v18L48 43Z" fill="#386980" stroke="#446a7b"/><path d="M12 31h5v6h-5zm9 0h5v6h-5zm9 0h5v6h-5zm9 0h5v6h-5z" fill="#d2e5eb"/>',
 "access-point": '<path d="M9 35h46v17H9Z" fill="#5c93aa" stroke="#426879"/><path d="M15 35V14m34 21V14" stroke="#426879" stroke-width="3"/><path d="M24 24q8-9 16 0m-20-5q12-14 24 0m-16 10q4-5 8 0" fill="none" stroke="#4b91aa" stroke-width="2"/><circle cx="17" cy="43" r="2" fill="#b7e7a4"/>',
 "phone": '<path d="M13 12h38v44H13Z" fill="#779bae" stroke="#425d6a" stroke-width="1.5"/><path d="M18 17h28v13H18Z" fill="#bfd9e0" stroke="#425d6a"/><path d="M19 37h26m-26 5h26m-26 5h26" stroke="#e3edf0" stroke-width="2"/><path d="M8 12q-4 20 0 39l8-2V14Z" fill="#426e86" stroke="#425d6a"/>',
}
def classic_svg(identifier):
    key = PurePosixPath(identifier).stem.lower()
    aliases = {"desktop":"pc","computer":"pc","workstation":"pc","firewall":"security","wireless":"access-point","bridge":"switch","switchl3":"switch-l3","smartphone":"phone","tablet":"laptop","ip-phone":"phone","home-voip":"phone","analog-phone":"phone","meraki-server":"server","historian":"server","server-co":"server","lap":"access-point","home-router":"access-point","repeater":"hub"}
    art = ART.get(aliases.get(key,key))
    if art is None:
        return None
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" aria-hidden="true">'+art+'</svg>').encode("utf-8")
