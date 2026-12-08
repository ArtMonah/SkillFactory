"use strict";

const byId = (id) => document.getElementById(id);
// Ссылки из новых запусков передают ключ в пути, старые — во фрагменте.
const key = location.pathname.match(/^\/session\/([\w-]+)\/$/)?.[1] || location.hash.slice(1);
// Ключом служит полный путь, поэтому одноимённые файлы можно выбрать отдельно.
const sources = new Map();
const picker = byId("picker");
let directory;
let requestNumber = 0;
let mode = "sources";
let archive;
let busy = false;

async function request(action, data) {
    let response;
    try {
        response = await fetch(action, {
            method: "POST",
            headers: {"Content-Type": "application/json", "X-Images-Prep-Key": key},
            body: JSON.stringify(data),
        });
    } catch {
        throw new Error("Сервер недоступен. Проверьте, что скрипт запущен, и откройте ссылку из терминала.");
    }
    if (!response.headers.get("Content-Type")?.includes("application/json")) {
        throw new Error("Сервер вернул неожиданный ответ. Откройте актуальную ссылку из терминала.");
    }
    const body = await response.json();
    if (!response.ok) {
        throw new Error(body.error);
    }
    return body;
}

function renderSources() {
    const list = byId("sources");
    list.replaceChildren();
    for (const [path, name] of sources) {
        const row = document.createElement("li");
        const label = document.createElement("span");
        label.textContent = name;
        label.title = path;
        const remove = document.createElement("button");
        remove.type = "button";
        remove.textContent = "Убрать";
        remove.setAttribute("aria-label", `Убрать ${name}`);
        remove.disabled = busy;
        remove.onclick = () => {
            sources.delete(path);
            renderSources();
        };
        row.append(label, remove);
        list.append(row);
    }
    byId("empty").hidden = sources.size > 0;
    byId("process").disabled = busy || !sources.size;
    byId("choose").disabled = busy || !key;
    byId("save-again").hidden = !archive;
    byId("save-again").disabled = busy;
}

function renderDirectory() {
    const locationBar = byId("location");
    const breadcrumbs = [];
    for (const crumb of directory.breadcrumbs ?? [{name: directory.path, path: directory.path}]) {
        const current = crumb.path === directory.path;
        const element = document.createElement(current ? "span" : "button");
        element.textContent = crumb.name;
        element.title = crumb.path;
        if (current) {
            element.setAttribute("aria-current", "location");
        } else {
            element.type = "button";
            element.onclick = () => navigate(crumb.path);
        }
        breadcrumbs.push(element);
    }
    locationBar.dataset.path = directory.path;
    locationBar.replaceChildren(...breadcrumbs);
    byId("parent").disabled = directory.parent === null;
    byId("add-folder").disabled = false;
    byId("save").disabled = false;

    const entries = byId("entries");
    entries.replaceChildren();
    // При сохранении рядом с папками видны только существующие ZIP.
    for (const entry of directory.entries) {
        if (entry.directory) {
            const button = document.createElement("button");
            button.type = "button";
            button.className = "directory";
            button.textContent = entry.name;
            button.onclick = () => navigate(entry.path);
            entries.append(button);
        } else if (mode === "sources" && entry.selectable !== false) {
            const label = document.createElement("label");
            const check = document.createElement("input");
            check.type = "checkbox";
            check.value = entry.path;
            check.dataset.name = entry.name;
            check.onchange = () => { byId("add-files").disabled = !entries.querySelector(":checked"); };
            label.append(check, entry.name);
            entries.append(label);
        } else if (mode === "sources" || entry.name.toLowerCase().endsWith(".zip")) {
            const file = document.createElement("div");
            file.className = "file";
            file.textContent = entry.name;
            if (mode === "sources") {
                file.title = "Формат не поддерживается";
            }
            entries.append(file);
        }
    }
    if (!entries.children.length) {
        entries.textContent = mode === "sources" ? "Папка пуста." : "Здесь нет ZIP-архивов или вложенных папок.";
    }
    byId("add-files").disabled = true;
}

async function navigate(path) {
    // Запоздавший ответ не должен вернуть пользователя в предыдущую папку.
    const currentRequest = ++requestNumber;
    byId("picker-status").textContent = "Открываю папку…";
    const entries = byId("entries");
    entries.setAttribute("aria-busy", "true");
    for (const id of ["parent", "add-folder", "add-files", "save"]) {
        byId(id).disabled = true;
    }
    let error = "";
    try {
        const result = await request("/browse", {path});
        if (currentRequest === requestNumber) {
            directory = result;
        }
    } catch (problem) {
        error = problem.message;
    }
    if (currentRequest === requestNumber) {
        if (directory) {
            // Если новую папку открыть не удалось, показываем последнюю доступную.
            renderDirectory();
        } else if (error) {
            entries.textContent = "Не удалось показать содержимое папки.";
        }
        entries.removeAttribute("aria-busy");
        byId("picker-status").textContent = error;
    }
}

function openPicker(nextMode) {
    mode = nextMode;
    const saving = mode === "save";
    byId("picker-title").textContent = saving ? "Куда сохранить архив?" : "Добавить исходные данные";
    byId("save-form").hidden = !saving;
    byId("source-actions").hidden = saving;
    if (saving) {
        byId("archive-name").value = archive.name;
    }
    picker.showModal();
    // Оба режима начинают с последней открытой папки.
    navigate(directory?.path ?? "");
}

function rememberSources(items) {
    for (const [path, name] of items) {
        sources.set(path, name);
    }
    picker.close();
    renderSources();
}

byId("choose").onclick = () => openPicker("sources");
byId("save-again").onclick = () => openPicker("save");
byId("close").onclick = () => picker.close();
byId("parent").onclick = () => navigate(directory.parent);
for (const shortcut of picker.querySelectorAll("[data-directory]")) {
    shortcut.onclick = () => navigate(shortcut.dataset.directory);
}
byId("add-folder").onclick = () => rememberSources([[directory.path, directory.path]]);
byId("add-files").onclick = () => {
    const checked = byId("entries").querySelectorAll(":checked");
    rememberSources(Array.from(checked, (item) => [item.value, item.dataset.name]));
};

byId("process").onclick = async () => {
    busy = true;
    archive = undefined;
    byId("result").hidden = true;
    byId("status").textContent = "Обрабатываю снимки…";
    renderSources();
    try {
        archive = await request("/process", {paths: Array.from(sources.keys())});
        byId("status").textContent = "Архив готов к сохранению.";
        openPicker("save");
    } catch (error) {
        byId("status").textContent = error.message;
    } finally {
        busy = false;
        renderSources();
    }
};

byId("save-form").onsubmit = async (event) => {
    event.preventDefault();
    if (busy || byId("save").disabled) {
        return;
    }
    busy = true;
    byId("save").disabled = true;
    byId("picker-status").textContent = "Сохраняю архив…";
    byId("status").textContent = "Сохраняю архив…";
    renderSources();
    const name = byId("archive-name").value.trim();
    try {
        const result = await request("/save", {archive: archive.archive, folder: directory.path, name});
        picker.close();
        byId("status").textContent = "Архив сохранён.";
        byId("result").textContent = result.description;
        byId("result").hidden = false;
    } catch (error) {
        byId("picker-status").textContent = error.message;
        byId("status").textContent = error.message;
    } finally {
        busy = false;
        byId("save").disabled = false;
        renderSources();
    }
};

if (!key) {
    byId("status").textContent = "Откройте полную ссылку из терминала.";
}
renderSources();
