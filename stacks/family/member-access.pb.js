// Traefik preserves the original Host on both routers. Only its private LAN/VPN
// router accepts the administration hostname. Never trust forwarded client IPs here.
routerUse((e) => {
    if (e.request.host === $os.getenv("HOMELAB_PINN_PRIVATE_HOST")) return e.next();

    const path = String(e.request.url.path);
    const method = String(e.request.method);
    const read = method === "GET" || method === "HEAD";
    const denied = () => e.json(403, {message: "Pinn administration requires the private address."});
    if (e.auth && (e.auth.collection().name !== "benutzer" ||
                   e.auth.getString("rolle") !== "mitglied")) return denied();

    // Disallow the PocketBase dashboard, system APIs, batch calls and alternate
    // sign-in methods. New Pinn endpoints require review before publication.
    if (read && (path === "/" || /^\/(js|css|vendor|i18n)\/[\w./-]+$/.test(path) ||
        /^\/[\w.-]+\.(png|ico|json|js|html)$/.test(path))) return e.next();
    if (read && ["/api/health", "/api/pinn/familie"].includes(path)) return e.next();
    if (method === "POST" && path === "/api/pinn/login") {
        const body = e.requestInfo().body;
        if (body.hauptadmin) return denied();
        const lib = require(`${__hooks}/pinn-benutzer.js`);
        const family = lib.findFamily(body.familie);
        if (!family) return denied();
        const profiles = $app.findRecordsByFilter("benutzer",
            "familie = {:family} && username = {:name}", "", 1, 0,
            {family: family.id, name: lib.cleanUsername(body.username)});
        if (profiles.length !== 1 || profiles[0].getString("rolle") !== "mitglied") return denied();
        return e.next();
    }
    if (!e.auth) return denied();
    if (path === "/api/collections/benutzer/auth-refresh" && method === "POST") return e.next();
    if (read && /^\/api\/collections\/(benutzer|familien)\/records(\/[a-z0-9]+)?$/.test(path)) return e.next();
    if (method === "POST" && ["/api/create-calendar-event", "/api/update-calendar-event",
        "/api/delete-calendar-event", "/api/get-calendar-event-raw"].includes(path)) return e.next();
    if (/^\/api\/pinn\/(bereiche|bereiche\/speichern|kalender|password|sitzungen\/(geraet|abmelden)|aufgaben|aufgaben\/erledigt)$/.test(path)) return e.next();
    return denied();
});
