// Черновик приёмки: локальное сохранение в IndexedDB + резервная копия на сервере.
(function () {
    "use strict";

    var DB_NAME = "milk_app", DB_VERSION = 1, STORE = "drafts", DRAFT_KEY = "receiving";
    var FIELDS = ["supplier", "machine", "batch", "arrival", "declared", "physical", "driver", "source", "note"];
    var CHECKS = { cooled: "is_cooled", delivered: "is_delivered", population: "is_population_milk" };

    function el(name) {
        if (name === "supplier") { return document.getElementById("supplierSearch"); }
        return document.getElementById("f_" + name);
    }

    function openDb() {
        return new Promise(function (resolve, reject) {
            var req = indexedDB.open(DB_NAME, DB_VERSION);
            req.onupgradeneeded = function () {
                if (!req.result.objectStoreNames.contains(STORE)) {
                    req.result.createObjectStore(STORE, { keyPath: "key" });
                }
            };
            req.onsuccess = function () { resolve(req.result); };
            req.onerror = function () { reject(req.error); };
        });
    }

    function dbPut(record) {
        return openDb().then(function (db) {
            return new Promise(function (resolve, reject) {
                var tx = db.transaction(STORE, "readwrite");
                tx.objectStore(STORE).put(record);
                tx.oncomplete = resolve;
                tx.onerror = function () { reject(tx.error); };
            });
        });
    }

    function dbGet(key) {
        return openDb().then(function (db) {
            return new Promise(function (resolve, reject) {
                var tx = db.transaction(STORE, "readonly");
                var req = tx.objectStore(STORE).get(key);
                req.onsuccess = function () { resolve(req.result || null); };
                req.onerror = function () { reject(req.error); };
            });
        });
    }

    function dbDelete(key) {
        return openDb().then(function (db) {
            return new Promise(function (resolve, reject) {
                var tx = db.transaction(STORE, "readwrite");
                tx.objectStore(STORE).delete(key);
                tx.oncomplete = resolve;
                tx.onerror = function () { reject(tx.error); };
            });
        });
    }

    function collect() {
        var payload = {};
        FIELDS.forEach(function (name) {
            var node = el(name);
            if (node) { payload[name] = node.value; }
        });
        payload.checks = {};
        Object.keys(CHECKS).forEach(function (key) {
            var box = el(key);
            payload.checks[key] = box ? box.checked : false;
        });
        return payload;
    }

    function isEmpty(payload) {
        return FIELDS.every(function (name) {
            if (name === "arrival" || name === "source") { return true; }
            return !payload[name];
        });
    }

    function apply(payload) {
        FIELDS.forEach(function (name) {
            var node = el(name);
            if (node && payload[name] !== undefined) { node.value = payload[name]; }
        });
        // после восстановления текста поставщика подставляем его ID
        var search = document.getElementById("supplierSearch");
        if (search) { search.dispatchEvent(new Event("input")); }
        });
        Object.keys(CHECKS).forEach(function (key) {
            var box = el(key);
            if (box && payload.checks) { box.checked = !!payload.checks[key]; }
        });
    }

    function setState(text, tone) {
        var node = document.getElementById("draftState");
        if (!node) { return; }
        node.textContent = text;
        node.className = "tag " + (tone || "st-skipped") + " plain";
    }

    function csrf() {
        var m = document.cookie.match(/(?:^|; )milk_csrf=([^;]+)/);
        return m ? decodeURIComponent(m[1]) : "";
    }

    // Резервная копия на сервере (не критично: при ошибке остаётся локальная)
    function syncServer(payload) {
        fetch("/api/drafts/" + DRAFT_KEY, {
            method: "PUT",
            headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf() },
            body: JSON.stringify({ payload: payload })
        }).catch(function () { /* оффлайн — ничего страшного */ });
    }

    var timer = null;
    function scheduleSave() {
        if (timer) { clearTimeout(timer); }
        timer = setTimeout(function () {
            var payload = collect();
            if (isEmpty(payload)) { return; }
            var record = { key: DRAFT_KEY, payload: payload, savedAt: new Date().toISOString() };
            dbPut(record).catch(function () {});
            syncServer(payload);
            var t = new Date();
            setState("черновик " + String(t.getHours()).padStart(2, "0") + ":" + String(t.getMinutes()).padStart(2, "0"), "st-pending");
        }, 600);
    }

    var OFFLINE_QUEUE = "queue";

    function queueBatch(payload) {
        return openDb().then(function (db) {
            return new Promise(function (resolve, reject) {
                var tx = db.transaction(OFFLINE_QUEUE, "readwrite");
                tx.objectStore(OFFLINE_QUEUE).add({ payload: payload, at: new Date().toISOString() });
                tx.oncomplete = resolve;
                tx.onerror = function () { reject(tx.error); };
            });
        });
    }

    function drainQueue() {
        if (!navigator.onLine) { return; }
        openDb().then(function (db) {
            var tx = db.transaction(OFFLINE_QUEUE, "readonly");
            var req = tx.objectStore(OFFLINE_QUEUE).getAll();
            req.onsuccess = function () {
                var items = req.result || [];
                if (!items.length) { return; }
                var csrf = (document.cookie.match(/(?:^|; )milk_csrf=([^;]+)/) || [])[1] || "";
                fetch("/api/offline/batches", {
                    method: "POST",
                    headers: { "Content-Type": "application/json", "X-CSRF-Token": decodeURIComponent(csrf) },
                    body: JSON.stringify(items.map(function (item) { return item.payload; }))
                }).then(function (r) { return r.json(); }).then(function (data) {
                    if (data && data.status === "ok") {
                        var clear = db.transaction(OFFLINE_QUEUE, "readwrite");
                        clear.objectStore(OFFLINE_QUEUE).clear();
                    }
                }).catch(function () {});
            };
        }).catch(function () {});
    }

    document.addEventListener("DOMContentLoaded", function () {
        var form = document.getElementById("receivingForm");
        if (!form) { return; }

        var keyNode = document.getElementById("draftKey");
        if (keyNode) { keyNode.value = DRAFT_KEY; }

        // ---- Автодополнение поставщика: имя → скрытый supplier_id ----
        var search = document.getElementById("supplierSearch");
        var hidden = document.getElementById("supplierId");
        if (search && hidden) {
            var syncSupplier = function () {
                var value = (search.value || "").trim().toLowerCase();
                var match = null;
                var options = document.querySelectorAll("#suppliersList option");
                for (var i = 0; i < options.length; i++) {
                    if ((options[i].value || "").toLowerCase() === value) { match = options[i]; break; }
                }
                hidden.value = match ? match.dataset.id : "";
            };
            search.addEventListener("input", syncSupplier);
            search.addEventListener("change", syncSupplier);

            form.addEventListener("submit", function (event) {
                syncSupplier();
                if (!hidden.value) {
                    event.preventDefault();
                    search.focus();
                    search.classList.add("is-invalid");
                }
            });
            search.addEventListener("input", function () { search.classList.remove("is-invalid"); });
        }

        // Восстановление черновика
        dbGet(DRAFT_KEY).then(function (record) {
            if (!record || !record.payload || isEmpty(record.payload)) { return; }
            apply(record.payload);
            setState("черновик восстановлен", "st-open");
        }).catch(function () {});

        // Автосохранение
        FIELDS.concat(Object.keys(CHECKS)).forEach(function (name) {
            var node = el(name);
            if (!node) { return; }
            node.addEventListener("input", scheduleSave);
            node.addEventListener("change", scheduleSave);
        });

        // Отправка: при недоступности сервера партия уходит в оффлайн-очередь
        form.addEventListener("submit", function (event) {
            var data = new FormData(form);
            event.preventDefault();
            fetch(form.action, { method: "POST", body: data, redirect: "follow" })
                .then(function (response) {
                    dbDelete(DRAFT_KEY).catch(function () {});
                    window.location.href = response.url || "/ui/receiving";
                })
                .catch(function () {
                    var arrivalInput = (data.get("arrival_datetime") || "").toString();
                    var arrival = arrivalInput ? new Date(arrivalInput) : new Date();
                    var payload = {
                        supplier_id: parseInt(data.get("supplier_id") || "0", 10),
                        machine_number: (data.get("machine_number") || "").toString().toUpperCase(),
                        batch_no: (data.get("batch_no") || "").toString() || ("OFF-" + Date.now()),
                        arrival_datetime: isNaN(arrival.getTime()) ? new Date().toISOString() : arrival.toISOString(),
                        declared_weight_kg: data.get("declared_weight_kg") || null,
                        physical_weight_kg: data.get("physical_weight_kg") || null,
                        driver_name: data.get("driver_name") || null,
                        is_cooled: !!data.get("is_cooled"),
                        is_delivered: !!data.get("is_delivered"),
                        is_population_milk: !!data.get("is_population_milk"),
                    };
                    queueBatch(payload).then(function () {
                        setState("партия в очереди", "st-open");
                        alert("Нет связи с сервером. Партия сохранена в оффлайн-очередь и уйдёт автоматически при восстановлении связи.");
                    });
                });
        });

        window.addEventListener("online", drainQueue);
        drainQueue();

        // Ctrl+Enter — сохранить, Esc — очистить черновик
        document.addEventListener("keydown", function (e) {
            if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
                e.preventDefault();
                form.requestSubmit();
            }
            if (e.key === "Escape") {
                dbDelete(DRAFT_KEY).catch(function () {});
                form.reset();
                setState("черновик", "st-skipped");
            }
        });
    });
})();
