/* =====================================================================
   Uber Eats Full Menu & Sides Exporter (Browser Console Snippet)  v3
   ---------------------------------------------------------------------
   HOW TO USE
   1. Open any Uber Eats restaurant page in Chrome and wait until the
      menu is visible.
   2. Open DevTools Console: Cmd+Option+J (Mac) or Ctrl+Shift+J (Windows).
   3. Paste this ENTIRE file and press Enter.
      (If Chrome asks, type  allow pasting  first, then paste again.)
   4. It automatically extracts:
      - Restaurant Info (name, address, rating, hours, cuisines)
      - All Menus & Categories (`standardItemsPayload`, `sections`, etc.)
      - All Menu Items (prices, descriptions, calories, dietary tags)
      - All Sides / Customizations / Modifier Groups (`getMenuItemV1`)
      And downloads multi-sheet Excel (.xlsx) + CSV files!
   ===================================================================== */
(async function uberEatsFullExporter() {
  "use strict";

  const MENU_COLS = [
    "Restaurant", "Menu", "Category", "Subsection", "Item", "Description",
    "Price", "Currency", "Calories", "Dietary / Tags", "Available", "Sold Out",
    "Has Customizations", "Sides & Customizations Summary", "Item ID",
    "Category ID", "Image URL", "Item URL"
  ];
  const SIDE_COLS = [
    "Restaurant", "Menu", "Category", "Item", "Item Price", "Currency",
    "Modifier Group", "Required", "Min Selections", "Max Selections",
    "Option", "Option Price", "Option Sold Out", "Parent Group", "Parent Option",
    "Depth", "Item ID", "Group ID", "Option ID"
  ];

  const clean = (s) => (s == null ? "" : String(s)).replace(/\s+/g, " ").trim();
  const txt = (v) => {
    if (v == null) return "";
    if (typeof v === "string") return clean(v);
    if (Array.isArray(v)) return clean(v.map(txt).filter(Boolean).join(", "));
    if (typeof v === "object") {
      for (const k of ["text", "title", "value", "label", "accessibilityText"]) {
        if (v[k]) return txt(v[k]);
      }
    }
    return clean(v);
  };
  const parsePrice = (p, defCur = "") => {
    if (p == null) return ["", defCur];
    if (typeof p === "number") return [(p / 100).toFixed(2), defCur];
    if (typeof p === "object") {
      const cur = p.currencyCode || p.currency || defCur;
      const amt = p.amount != null ? p.amount : (p.value != null ? p.value : p.price);
      if (amt != null) return parsePrice(amt, cur);
      if (p.text || p.formatted) return parsePrice(p.text || p.formatted, cur);
      return ["", cur];
    }
    const m = String(p).match(/([+-]?\d+(?:[.,]\d{1,2})?)/);
    return [m ? Number(m[1].replace(",", ".")).toFixed(2) : clean(p), defCur];
  };

  function parseCustomizations(obj, defCur = "") {
    const groups = obj.customizationsList || obj.customizations || obj.childCustomizationList || obj.modifierGroups || [];
    if (!Array.isArray(groups) || !groups.length) return { records: [], summary: "" };
    const records = [];
    const summaries = [];

    const walk = (gList, pGroup = "", pOpt = "", depth = 0) => {
      for (const g of gList) {
        if (!g || typeof g !== "object") continue;
        const gTitle = txt(g.title || g.name) || "Options";
        const gId = clean(g.uuid || g.id);
        const minP = g.minPermitted != null ? g.minPermitted : g.minSelections;
        const maxP = g.maxPermitted != null ? g.maxPermitted : g.maxSelections;
        const req = Number(minP) > 0;
        const opts = g.options || g.customizationOptions || g.choices || [];
        const labels = [];

        for (const o of opts) {
          if (!o || typeof o !== "object") continue;
          const oTitle = txt(o.title || o.name);
          if (!oTitle) continue;
          const oId = clean(o.uuid || o.id);
          const [oPrice, oCur] = parsePrice(o.price || o.displayPrice, defCur);
          records.push({
            Currency: oCur || defCur,
            "Modifier Group": gTitle,
            Required: req ? "Yes" : "No",
            "Min Selections": minP != null ? String(minP) : "",
            "Max Selections": maxP != null ? String(maxP) : "",
            Option: oTitle,
            "Option Price": oPrice,
            "Option Sold Out": o.isSoldOut ? "Yes" : "No",
            "Parent Group": pGroup,
            "Parent Option": pOpt,
            Depth: String(depth),
            "Group ID": gId,
            "Option ID": oId,
          });
          labels.push(Number(oPrice) > 0 ? `${oTitle} (+${oPrice})` : oTitle);
          const child = o.childCustomizationList || o.customizationsList || [];
          if (Array.isArray(child) && child.length) walk(child, gTitle, oTitle, depth + 1);
        }
        if (depth === 0 && labels.length) {
          const rule = req ? `Required${minP != null ? `, min ${minP}` : ""}` : `Optional${maxP != null ? `, max ${maxP}` : ""}`;
          summaries.push(`[${rule}] ${gTitle}: ${labels.join(", ")}`);
        }
      }
    };
    walk(groups);
    return { records, summary: summaries.join(" | ") };
  }

  function findStoreObject() {
    const isStore = (o) => o && typeof o === "object" && !Array.isArray(o) &&
      (o.catalogSectionsMap || o.catalogItemsMap || (Array.isArray(o.sections) && o.sections.length && o.title));

    // 1. Embedded script tags
    for (const s of document.querySelectorAll("script")) {
      const t = (s.textContent || "").trim();
      if (!t || (!t.includes("catalogSectionsMap") && !t.includes("catalogItemsMap"))) continue;
      try {
        if (t.startsWith("{")) {
          const j = JSON.parse(t);
          if (isStore(j)) return j;
          if (j.data && isStore(j.data)) return j.data;
        }
      } catch (e) {}
    }

    // 2. React fiber tree
    const fiberKey = (el) => {
      if (!el) return null;
      for (const k in el) if (k.startsWith("__reactFiber$") || k.startsWith("__reactInternalInstance$")) return el[k];
      return null;
    };
    let fib = fiberKey(document.querySelector("main")) || fiberKey(document.querySelector("#root, #__next")) || fiberKey(document.body);
    if (!fib) return null;
    while (fib.return) fib = fib.return;
    const seenF = new Set();
    const seenO = new WeakSet();
    let budget = 250000;
    let found = null;
    const scan = (o, d) => {
      if (!o || typeof o !== "object" || d > 6 || budget-- < 0 || seenO.has(o) || found) return;
      seenO.add(o);
      if (isStore(o)) { found = o; return; }
      if (d < 6) for (const k in o) if (o[k] && typeof o[k] === "object") scan(o[k], d + 1);
    };
    const visit = (f, d) => {
      if (!f || found || seenF.has(f) || d > 180 || budget-- < 0) return;
      seenF.add(f);
      scan(f.memoizedProps, 0);
      scan(f.memoizedState, 0);
      let c = f.child;
      while (c && !found) { visit(c, d + 1); c = c.sibling; }
    };
    visit(fib, 0);
    return found;
  }

  function extractFromStore(data, forcedMenuName = "") {
    const rest = txt(data.title || data.name) || clean(document.title.replace(/\s*[|\u2013-].*$/, "")) || "Restaurant";
    const storeUuid = clean(data.storeUuid || data.uuid || data.id);
    const cur = clean(data.currencyCode || data.currency);
    const itemsMap = Object.assign({}, data.catalogItemsMap || {}, data.itemsMap || {}, data.items || {});
    const sections = data.sections || [];
    const titleByUuid = {};
    sections.forEach((s) => { if (s && s.uuid) titleByUuid[s.uuid] = txt(s.title || s.name); });
    const subMap = data.subsectionsMap || {};

    let activeMenu = forcedMenuName;
    if (!activeMenu && sections.length) {
      const sel = sections.find((s) => s && (s.isSelected || s.isActive)) || (sections.length === 1 ? sections[0] : null);
      if (sel) activeMenu = txt(sel.title || sel.name);
    }

    const menuRows = [];
    const seen = new Set();
    const addItem = (menuName, menuUuid, catName, catUuid, item) => {
      if (!item || typeof item !== "object") return;
      if (item.payload && typeof item.payload === "object" && (item.payload.title || item.payload.name)) item = item.payload;
      const title = txt(item.title || item.name);
      if (!title) return;
      const itemId = clean(item.uuid || item.id || item.menuItemUuid);
      const [price, itemCur] = parsePrice(item.price || item.priceTagline || item.displayPrice, cur);
      const sig = `${menuName}|${catName}|${itemId || title}|${price}`;
      if (seen.has(sig)) return;
      seen.add(sig);

      const apiSecId = clean(item.sectionUuid || item.sectionId || menuUuid);
      const apiSubId = clean(item.subsectionUuid || item.subsectionId || catUuid);
      const subName = (apiSubId !== catUuid && subMap[apiSubId]) ? txt(subMap[apiSubId].title || subMap[apiSubId].name) : "";
      const cals = item.nutritionalInfo && item.nutritionalInfo.calories ? txt(item.nutritionalInfo.calories) : "";
      const tags = txt(item.dietaryLabels || item.itemTags || []);
      const img = item.imageUrl || item.image || "";
      const imgUrl = typeof img === "object" ? (img.url || img.href || "") : img;

      menuRows.push({
        Restaurant: rest,
        Menu: menuName || "Main Menu",
        Category: catName || "Uncategorized",
        Subsection: subName,
        Item: title,
        Description: txt(item.itemDescription || item.description),
        Price: price,
        Currency: itemCur || cur,
        Calories: cals,
        "Dietary / Tags": tags,
        Available: item.isSoldOut ? "No" : "Yes",
        "Sold Out": item.isSoldOut ? "Yes" : "No",
        "Has Customizations": item.hasCustomizations ? "Yes" : (item.hasCustomizations === false ? "No" : "Unknown"),
        "Sides & Customizations Summary": "",
        "Item ID": itemId,
        "Category ID": clean(catUuid || apiSubId),
        "Image URL": clean(imgUrl),
        "Item URL": clean(item.canonicalUrl || item.shareUrl || item.url),
        _secId: apiSecId,
        _subId: apiSubId,
        _hasCustRaw: item.hasCustomizations,
      });
    };

    const csm = data.catalogSectionsMap || {};
    for (const secUuid of Object.keys(csm)) {
      const entries = csm[secUuid];
      if (!Array.isArray(entries)) continue;
      const mapped = titleByUuid[secUuid] || "";
      for (const entry of entries) {
        if (!entry || typeof entry !== "object") continue;
        const payload = entry.payload || {};
        const block = payload.standardItemsPayload || payload.regularCarouselPayload || payload.horizontalGridPayload || payload.featuredItemsPayload;
        const blockUuid = entry.catalogSectionUUID || secUuid;
        if (block && Array.isArray(block.catalogItems || block.items)) {
          const catTitle = txt(block.title || block.name) || mapped || "Menu";
          const items = block.catalogItems || block.items;
          items.forEach((it) => addItem(mapped || activeMenu || "Main Menu", secUuid, catTitle, blockUuid, itemsMap[it.uuid] ? Object.assign({}, itemsMap[it.uuid], it) : it));
        } else {
          const it = (entry.uuid && itemsMap[entry.uuid]) || entry.payload || entry;
          addItem(mapped || activeMenu || "Main Menu", secUuid, mapped || "Menu", blockUuid, it);
        }
      }
    }
    return { rest, storeUuid, cur, sections, menuRows };
  }

  console.log("%cUber Eats Full Exporter v3", "font-weight:bold;color:#276EF1;font-size:14px");
  const primaryData = findStoreObject();
  if (!primaryData) {
    console.warn("Could not find store data in React/embedded JSON. Scroll the menu and try again.");
    return;
  }

  const locale = (document.documentElement.lang || navigator.language || "en-US");
  const base = extractFromStore(primaryData);
  const allMenuRows = [...base.menuRows];

  // Fetch extra menus if `sections` has menus not yet in `catalogSectionsMap`
  const csmKeys = new Set(Object.keys(primaryData.catalogSectionsMap || {}));
  for (const sec of base.sections || []) {
    if (!sec || !sec.uuid || csmKeys.has(sec.uuid) || !base.storeUuid) continue;
    try {
      const resp = await fetch(`/_p/api/getStoreV1?localeCode=${encodeURIComponent(locale)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "x-csrf-token": "x" },
        credentials: "include",
        body: JSON.stringify({ storeUuid: base.storeUuid, sectionUuid: sec.uuid, diningMode: "DELIVERY" }),
      });
      if (resp.ok) {
        const j = await resp.json();
        if (j && j.data) {
          const extra = extractFromStore(j.data, txt(sec.title || sec.name));
          allMenuRows.push(...extra.menuRows);
        }
      }
    } catch (e) {}
  }

  // Fetch sides & customizations via getMenuItemV1
  const sideRows = [];
  const targets = allMenuRows.filter((r) => r["Item ID"] && r._hasCustRaw !== false);
  if (base.storeUuid && targets.length) {
    console.log(`Fetching sides & customizations for ${targets.length} item(s)...`);
    let idx = 0;
    const worker = async () => {
      while (idx < targets.length) {
        const r = targets[idx++];
        try {
          const resp = await fetch(`/_p/api/getMenuItemV1?localeCode=${encodeURIComponent(locale)}`, {
            method: "POST",
            headers: { "Content-Type": "application/json", "x-csrf-token": "x" },
            credentials: "include",
            body: JSON.stringify({
              storeUuid: base.storeUuid,
              menuItemUuid: r["Item ID"],
              sectionUuid: r._secId || r["Category ID"] || "",
              subsectionUuid: r._subId || "",
            }),
          });
          if (resp.ok) {
            const j = await resp.json();
            const d = (j && j.data) || j || {};
            const { records, summary } = parseCustomizations(d, r.Currency || base.cur);
            if (summary) r["Sides & Customizations Summary"] = summary;
            if (records.length) r["Has Customizations"] = "Yes";
            records.forEach((rec) => {
              sideRows.push(Object.assign({
                Restaurant: r.Restaurant,
                Menu: r.Menu,
                Category: r.Category,
                Item: r.Item,
                "Item Price": r.Price,
                "Item ID": r["Item ID"],
              }, rec));
            });
          }
        } catch (e) {}
        await new Promise((res) => setTimeout(res, 80));
      }
    };
    await Promise.all([0, 1, 2, 3].map(worker));
  }

  allMenuRows.forEach((r) => { delete r._secId; delete r._subId; delete r._hasCustRaw; });

  // Restaurant Info rows
  const loc = primaryData.location || {};
  const rating = primaryData.rating || {};
  const infoRows = [
    { Field: "Restaurant Name", Value: base.rest },
    { Field: "Store UUID", Value: base.storeUuid },
    { Field: "Store URL", Value: location.href },
    { Field: "Currency", Value: base.cur },
    { Field: "Rating", Value: rating.ratingValue != null ? String(rating.ratingValue) : "" },
    { Field: "Review Count", Value: rating.reviewCount != null ? String(rating.reviewCount) : "" },
    { Field: "Cuisines", Value: txt(primaryData.cuisineList || primaryData.categories || []) },
    { Field: "Address", Value: [loc.address, loc.city, loc.region, loc.postalCode, loc.country].filter(Boolean).join(", ") },
  ];

  const download = (fn, data, mime) => {
    const url = URL.createObjectURL(new Blob([data], { type: mime }));
    const a = document.createElement("a"); a.href = url; a.download = fn;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 4000);
  };
  const toCsv = (cols, rows) => {
    const esc = (v) => `"${String(v == null ? "" : v).replace(/"/g, '""')}"`;
    return "\uFEFF" + [cols.join(",")].concat(rows.map((r) => cols.map((c) => esc(r[c])).join(","))).join("\r\n");
  };

  const stem = base.rest.toLowerCase().replace(/[^\w\s-]/g, "").replace(/\s+/g, "_").slice(0, 50) || "ubereats_menu";
  download(`${stem}.csv`, toCsv(MENU_COLS, allMenuRows), "text/csv;charset=utf-8");
  if (sideRows.length) download(`${stem}_sides.csv`, toCsv(SIDE_COLS, sideRows), "text/csv;charset=utf-8");

  try {
    if (typeof XLSX === "undefined") {
      await new Promise((res, rej) => {
        const s = document.createElement("script");
        s.src = "https://cdn.sheetjs.com/xlsx-0.20.3/package/dist/xlsx.full.min.js";
        s.onload = res; s.onerror = rej; document.head.appendChild(s);
      });
    }
    if (typeof XLSX !== "undefined") {
      const wb = XLSX.utils.book_new();
      XLSX.utils.book_append_sheet(wb, XLSX.utils.json_to_sheet(allMenuRows, { header: MENU_COLS }), "Menu Items");
      if (sideRows.length) {
        XLSX.utils.book_append_sheet(wb, XLSX.utils.json_to_sheet(sideRows, { header: SIDE_COLS }), "Sides & Customizations");
      }
      XLSX.utils.book_append_sheet(wb, XLSX.utils.json_to_sheet(infoRows, { header: ["Field", "Value"] }), "Restaurant Info");
      download(`${stem}.xlsx`, XLSX.write(wb, { bookType: "xlsx", type: "array" }), "application/octet-stream");
    }
  } catch (e) { console.warn("Could not load SheetJS for .xlsx; CSV files downloaded."); }

  console.log(`%cDone! Items: ${allMenuRows.length} | Sides/Options: ${sideRows.length}`, "color:#0a7d32;font-weight:bold");
})();
