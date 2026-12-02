const state = { wallets: [], nodes: [], partitioned: false, refreshTimer: null };
const $ = (id) => document.getElementById(id);

function toast(message, error = false) {
  const element = $("toast");
  element.textContent = message;
  element.classList.toggle("error", error);
  element.classList.add("show");
  clearTimeout(toast.timeout);
  toast.timeout = setTimeout(() => element.classList.remove("show"), 3800);
}

function log(message) {
  const list = $("activity-log");
  if (list.children.length === 1 && list.children[0].classList.contains("muted")) list.replaceChildren();
  const item = document.createElement("li");
  item.textContent = `${new Date().toLocaleTimeString()} · ${message}`;
  list.prepend(item);
  while (list.children.length > 30) list.lastElementChild.remove();
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
  return data;
}

function activeNode() { return Number($("node-select").value); }
function short(value, length = 16) { return value ? `${value.slice(0, length)}…${value.slice(-8)}` : "-"; }
function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]);
}

function renderWallets() {
  const select = $("wallet-select");
  const miner = $("miner-select");
  const selected = select.value;
  select.innerHTML = state.wallets.length ? "" : '<option value="">Спочатку створіть гаманець</option>';
  miner.innerHTML = state.wallets.length ? "" : '<option value="">Створіть або виберіть гаманець</option>';
  for (const wallet of state.wallets) {
    for (const target of [select, miner]) {
      const option = document.createElement("option");
      option.value = wallet.address;
      option.textContent = `${wallet.name} · ${short(wallet.address, 12)}`;
      target.append(option);
    }
  }
  if (state.wallets.some((wallet) => wallet.address === selected)) select.value = selected;
  if (!miner.value && state.wallets.length) miner.value = state.wallets[0].address;
  renderWalletDetails();
}

function selectedWallet() { return state.wallets.find((wallet) => wallet.address === $("wallet-select").value); }

function renderWalletDetails() {
  const wallet = selectedWallet();
  const detail = $("wallet-details");
  if (!wallet) {
    detail.innerHTML = '<span class="muted">Ключі створюються лише для цього сеансу демонстрації.</span>';
    $("wallet-balance").textContent = "-";
    return;
  }
  detail.innerHTML = `<span class="wallet-address">${esc(wallet.address)}</span><div class="wallet-controls"><button type="button" class="text-button" id="copy-address">Копіювати адресу</button><button type="button" class="text-button" id="toggle-secret">Показати приватний ключ</button></div><div id="secret-value" class="wallet-secret" hidden>${esc(wallet.secret)}</div>`;
  $("copy-address").addEventListener("click", async () => {
    await navigator.clipboard.writeText(wallet.address);
    toast("Адресу скопійовано.");
  });
  $("toggle-secret").addEventListener("click", () => {
    const secret = $("secret-value");
    secret.hidden = !secret.hidden;
    $("toggle-secret").textContent = secret.hidden ? "Показати приватний ключ" : "Приховати приватний ключ";
  });
  refreshAccount();
}

async function refreshAccount() {
  const wallet = selectedWallet();
  if (!wallet) return;
  try {
    const account = await api(`/api/account?node=${activeNode()}&address=${encodeURIComponent(wallet.address)}`);
    $("wallet-balance").textContent = `${account.balance} од. · nonce ${account.next_nonce}`;
  } catch (_) {
    $("wallet-balance").textContent = "недоступний";
  }
}

function renderNodes(nodes) {
  $("node-cards").innerHTML = nodes.map((node) => `
    <article class="node-card">
      <div class="node-title"><strong>Вузол ${node.port}</strong><span class="state-pill ${node.valid ? "state-ok" : "state-bad"}">${node.valid ? "ЛАНЦЮГ КОРЕКТНИЙ" : "ПОМИЛКА ЛАНЦЮГА"}</span></div>
      <div class="node-metrics"><div><span>Висота</span><strong>${node.height}</strong></div><div><span>Складність</span><strong>${node.difficulty}</strong></div><div><span>Піри</span><strong>${node.peers.length}</strong></div></div>
      <div class="hash">Tip: ${esc(node.tip_hash)}</div>
    </article>`).join("");
}

async function refreshChain() {
  const result = await api(`/api/chain?node=${activeNode()}`);
  const chain = result.chain;
  const status = state.nodes.find((node) => node.port === activeNode());
  $("chain-summary").textContent = `${chain.length} блоків · ${status?.valid ? "повна перевірка пройдена" : "перевірте стан вузла"}`;
  $("chain-list").innerHTML = chain.slice().reverse().map((entry) => {
    const header = entry.header;
    return `<div class="block-row"><span class="block-height">#${header.index}</span><code class="block-hash" title="${esc(header.hash || "")}">${esc(header.previous_hash)}<br><span class="muted">Merkle ${esc(header.merkle_root)}</span></code><span class="block-meta">diff ${header.difficulty}<br>nonce ${header.nonce}</span><span class="block-meta">${entry.transactions.length} tx</span></div>`;
  }).join("");
  const pool = result.mempool;
  $("mempool-count").textContent = pool.length;
  $("mempool-list").innerHTML = pool.length ? `<table><thead><tr><th>Відправник</th><th>Сума</th><th>Комісія</th><th>Nonce</th></tr></thead><tbody>${pool.map((tx) => `<tr><td><code>${esc(short(tx.sender, 14))}</code></td><td>${tx.amount}</td><td>${tx.fee}</td><td>${tx.nonce}</td></tr>`).join("")}</tbody></table>` : '<p class="empty-state">Мемпул порожній</p>';
}

async function refresh() {
  try {
    const data = await api("/api/status");
    state.nodes = data.nodes;
    state.partitioned = data.partitioned;
    renderNodes(data.nodes);
    $("network-mode").textContent = data.partitioned ? "Вузол 8103 ізольований" : "Зв'язок активний";
    $("partition-button").textContent = data.partitioned ? "Відновити зв'язок вузла 8103" : "Ізолювати вузол 8103";
    $("connection-label").textContent = "3 вузли онлайн";
    $("connection-label").previousElementSibling.style.background = "#48c78e";
    $("next-difficulty").textContent = data.nodes.find((node) => node.port === activeNode())?.next_difficulty ?? "-";
    await refreshChain();
    await refreshAccount();
  } catch (error) {
    $("connection-label").textContent = "Немає зв'язку";
    $("connection-label").previousElementSibling.style.background = "#e05d6f";
    toast(error.message, true);
  }
}

async function action(button, task, successMessage) {
  button.disabled = true;
  try {
    const result = await task();
    if (successMessage) toast(successMessage);
    if (successMessage) log(successMessage);
    await refresh();
    return result;
  } catch (error) {
    toast(error.message, true);
    log(`Помилка: ${error.message}`);
    return null;
  } finally {
    button.disabled = false;
  }
}

function renderOutput(target, content) {
  target.innerHTML = `<pre>${esc(content)}</pre>`;
}

$("create-wallet").addEventListener("click", async (event) => {
  const wallet = await action(event.currentTarget, () => api("/api/wallet", { method: "POST", body: "{}" }), "Гаманець створено.");
  if (!wallet) return;
  state.wallets.push({ ...wallet, name: `Гаманець ${state.wallets.length + 1}` });
  renderWallets();
  $("wallet-select").value = wallet.address;
  renderWalletDetails();
  log(`Створено адресу ${wallet.address.slice(0, 16)}…`);
});

$("wallet-select").addEventListener("change", () => { renderWalletDetails(); refreshAccount(); });
$("node-select").addEventListener("change", () => { refresh(); $("export-button").href = `/api/export?node=${activeNode()}`; });

$("transfer-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const wallet = selectedWallet();
  if (!wallet) return toast("Спочатку створіть гаманець-відправник.", true);
  const result = await action(event.submitter, () => api("/api/transaction", {
    method: "POST",
    body: JSON.stringify({ node: activeNode(), secret: wallet.secret, recipient: $("recipient").value.trim(), amount: $("amount").value, fee: $("fee").value }),
  }), "Транзакцію підписано й додано до мемпулу.");
  if (result) {
    log(`Transaction ${result.accepted}`);
    $("merkle-result").textContent = `Прийнято: ${result.accepted}\nБаланс до включення: ${result.balance} од.`;
  }
});

$("mine-button").addEventListener("click", async (event) => {
  const miner = $("miner-select").value;
  if (!miner) return toast("Виберіть адресу майнера.", true);
  const result = await action(event.currentTarget, () => api("/api/mine", { method: "POST", body: JSON.stringify({ node: activeNode(), miner }) }), "Блок успішно намайно.");
  if (result) log(`Блок #${result.height}, hash ${result.hash}`);
});

$("validate-button").addEventListener("click", async (event) => {
  const result = await action(event.currentTarget, () => api("/api/validate", { method: "POST", body: "{}" }));
  if (result) {
    const lines = Object.entries(result.results).map(([node, status]) => `Вузол ${node}: ${status.valid ? "валідний" : "НЕВАЛІДНИЙ"}`);
    log(lines.join(" · "));
    toast(lines.join(" · "));
  }
});

$("sync-button").addEventListener("click", async (event) => {
  const result = await action(event.currentTarget, () => api("/api/sync", { method: "POST", body: JSON.stringify({ all: true }) }), "Вузли синхронізовано.");
  if (result) log(JSON.stringify(result.results));
});

$("partition-button").addEventListener("click", async (event) => {
  const result = await action(event.currentTarget, () => api("/api/partition", { method: "POST", body: JSON.stringify({ isolated: !state.partitioned }) }));
  if (result) {
    const message = result.partitioned ? "Вузол 8103 ізольовано від вузлів 8101 і 8102." : "Зв'язок усіх трьох вузлів відновлено.";
    toast(message);
    log(message);
  }
});

$("reset-button").addEventListener("click", async (event) => {
  if (!confirm("Скинути ланцюги трьох локальних вузлів до генезису? Гаманці в пам'яті цієї вкладки залишаться.")) return;
  const result = await action(event.currentTarget, () => api("/api/reset", { method: "POST", body: "{}" }), "Три вузли перезапущено з генезис-блоком.");
  if (result) log("Локальну мережу скинуто.");
});

$("fork-button").addEventListener("click", async (event) => {
  const target = $("fork-result");
  target.innerHTML = '<p class="muted">Скидання мережі, побудова гілок і синхронізація вузлів...</p>';
  const result = await action(event.currentTarget, () => api("/api/fork-demo", { method: "POST", body: "{}" }));
  if (!result) return target.replaceChildren();
  const summary = result.after.map((node) => `Вузол ${node.port}: висота ${node.height}, mempool ${node.mempool}, ${node.valid ? "valid" : "invalid"}`).join("\n");
  const orphanedPools = Object.entries(result.mempools).map(([port, pool]) => `Вузол ${port}: ${pool.some((tx) => tx.txid === result.orphaned_transaction) ? "осиротілу транзакцію повернуто в мемпул" : "транзакції немає"}`).join("\n");
  renderOutput(target, `Коротка гілка: ${result.short_branch.height} блоки\nВажча гілка: ${result.heavier_branch.height} блоки\nTX: ${result.orphaned_transaction}\n${summary}\n${orphanedPools}`);
  toast("Fork/reorg завершився: вузли прийняли гілку з більшою роботою.");
  log("Виконано partition, fork, reorganization і перевірку orphaned transaction.");
});

$("attacks-button").addEventListener("click", async (event) => {
  const target = $("attacks-result");
  target.innerHTML = "<p class=\"muted\">Виконуються п'ять сценаріїв атак...</p>";
  const result = await action(event.currentTarget, () => api("/api/attacks", { method: "POST", body: "{}" }));
  if (result) {
    renderOutput(target, result.output);
    toast("Виконано п'ять перевірок атак.");
    log("П'ять атак відхилено або виявлено.");
  }
});

$("experiment-button").addEventListener("click", async (event) => {
  const target = $("experiment-result");
  target.innerHTML = '<p class="muted">Виконується 40 вимірювань Proof of Work...</p>';
  const result = await action(event.currentTarget, () => api("/api/experiment", { method: "POST", body: "{}" }));
  if (!result) return;
  const rows = result.results.map((row) => `<tr><td>${row.difficulty_hex_zeroes}</td><td>${Number(row.mean_seconds).toFixed(6)} с</td><td>${Number(row.standard_deviation).toFixed(6)} с</td></tr>`).join("");
  target.innerHTML = `<div class="table-wrap"><table><thead><tr><th>Нулів</th><th>Середнє</th><th>Ст. відхилення</th></tr></thead><tbody>${rows}</tbody></table></div><img src="${result.image}?t=${Date.now()}" alt="Графік часу майнінгу для чотирьох рівнів складності">`;
  toast("Експеримент завершено: 40 вимірювань.");
  log("Proof of Work: 40 вимірювань для складностей 1-4, графік оновлено.");
});

$("merkle-button").addEventListener("click", async (event) => {
  const target = $("merkle-result");
  target.textContent = "Обчислення доказу...";
  const result = await action(event.currentTarget, () => api(`/api/merkle-proof?node=${activeNode()}&height=${encodeURIComponent($("block-height").value)}&transaction=${encodeURIComponent($("tx-index").value)}`));
  if (result) {
    target.textContent = JSON.stringify(result, null, 2);
    toast(result.verified ? "Доказ Меркла коректний." : "Доказ Меркла не пройшов перевірку.", !result.verified);
  }
});

$("export-button").addEventListener("click", () => log(`Експортовано JSON ланцюга вузла ${activeNode()}.`));
$("import-file").addEventListener("change", async (event) => {
  const file = event.target.files[0];
  if (!file) return;
  try {
    const chain = JSON.parse(await file.text());
    const result = await api("/api/load", { method: "POST", body: JSON.stringify({ node: activeNode(), chain }) });
    toast(`Ланцюг завантажено й перевірено, висота ${result.height}.`);
    log(`Імпортовано валідний ланцюг у вузол ${activeNode()}.`);
    await refresh();
  } catch (error) {
    toast(error.message, true);
    log(`Помилка імпорту: ${error.message}`);
  } finally {
    event.target.value = "";
  }
});

$("clear-log").addEventListener("click", () => { $("activity-log").innerHTML = '<li class="muted">Журнал очищено.</li>'; });

$("export-button").href = `/api/export?node=${activeNode()}`;
refresh();
state.refreshTimer = setInterval(refresh, 5000);
