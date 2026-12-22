"use strict";

const $ = (selector) => document.querySelector(selector);
const dialog = $("dialog");
const money = (n) =>
  "$" + (n / 100).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const delta = (n) => (n >= 0 ? "+" : "−") + money(Math.abs(n));
const esc = (str) =>
  String(str).replace(
    /[&<>"']/g,
    (x) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[x],
  );
const icon = (id) => `<svg aria-hidden="true"><use href="#icon-${id}"/></svg>`;
const btn = (action, text, cls = "link", disabled = false) =>
  `<button type="button" class="${cls}" data-action="${action}" ${disabled ? "disabled" : ""}>${text}</button>`;
const demo = {
  coffee: "咖啡机保留容量和类型，先找 8 bar，没有就看 9、7。用礼品卡。",
  laptop: "笔记本换最便宜的 i7 或更高配置。",
  both: "咖啡机要 8 bar，没有就看 9、7。电脑换最便宜的 i7 或以上，用礼品卡。",
  removeLaptop: "电脑先不换了",
  removeCoffee: "咖啡机先不换了",
  gift: "用礼品卡",
  credit: "改用信用卡",
  again: "重新报价",
  handoff: "转人工",
};
const names = {
  "Espresso Machine": "咖啡机",
  Laptop: "笔记本电脑",
  "Vacuum Cleaner": "吸尘器",
  "Wall Clock": "挂钟",
  "Desk Lamp": "台灯",
};
const labels = {
  verify: "身份核验",
  message: "处理对话",
  preview: "更新清单",
  confirm: "提交确认",
  simulate: "模拟变化",
  reset: "重置场景",
  interpret: "开始解析",
  resolve: "撤回待核对条件",
  plan_start: "创建查询计划",
  plan_claim: "领取步骤",
  plan_step: "模型决策",
  plan_stop: "暂停查询",
  plan_resume: "恢复查询",
};
const outcomes = {
  ok: "完成",
  applied: "已登记",
  replay: "返回原回执",
  changed: "复核失败",
  stale: "旧版本",
  blocked: "已拦截",
  closed: "订单已关闭",
  identity: "身份不符",
  concurrent: "状态已更新",
};
let state,
  busy = false,
  timer,
  pendingVersion,
  withdrawal,
  capabilities,
  driving = false;
const path = () => "/api/sessions/" + state.session_id;

function notify(text) {
  const bar = $(".notice");
  clearTimeout(timer);
  bar.hidden = false;
  bar.textContent = text;
  timer = setTimeout(() => (bar.hidden = true), 3900);
}
async function request(url, data) {
  const response = await fetch(
    url,
    data === undefined
      ? { cache: "no-store" }
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(data),
        },
  );
  const result = await response.json();
  if (!response.ok) {
    if (result.state) render(result.state);
    throw Object.assign(new Error(result.message || "请检查输入格式后再试。"), {
      status: response.status,
    });
  }
  return result;
}
async function post(action, body = {}) {
  if (busy) return;
  busy = true;
  document.body.classList.add("busy");
  $("#send button").disabled = true;
  document.querySelector("main").setAttribute("aria-busy", "true");
  if (action === "message") notify("正在核对换货条件…");
  try {
    const result = await request(path() + "/" + action, body);
    $(".notice").hidden = true;
    render(result);
    return true;
  } catch (error) {
    $(".notice").hidden = true;
    if (action === "verify") $(".form-message").textContent = error.message;
    else if (!error.status) notify("连接中断，请刷新查看实际状态。重复确认同一版本不会重复写入。");
    else notify(error.message);
    return false;
  } finally {
    busy = false;
    document.body.classList.remove("busy");
    $("#send button").disabled = false;
    $("main").removeAttribute("aria-busy");
  }
}

function render(next) {
  if (state?.session_id === next.session_id && next.revision < state.revision) return;
  state = next;
  const { verified, preview, receipt, order, preferences: p, writes, unavailable, low_balance } = state;
  sessionStorage.setItem("retail-session", state.session_id);
  const step = !verified ? 0 : receipt ? 4 : preview?.can_confirm ? 2 : 1;
  $("#steps").innerHTML = ["核验身份", "选择商品", "确认清单", "提交申请"]
    .map(
      (title, i) => `
    <li class="${i < step ? "past" : i === step ? "current" : ""}" ${i === step ? 'aria-current="step"' : ""}>
      <b>${i < step ? icon("check") : i + 1}</b>${title}
    </li>`,
    )
    .join("");
  $("#trace").disabled = $("#reset").disabled = !verified;
  $("#start").hidden = verified;
  $(".workspace").hidden = $("footer").hidden = !verified;
  $("#workbench").hidden = !verified;
  $("#reset").hidden = state.scope === "shared" || capabilities.pilot;
  if (!verified) {
    $("#subtitle").textContent = "先核验顾客身份，再收集本次换货需求。";
    return;
  }
  $("#session-kind").textContent = state.scope === "shared" ? "共享订单" : "隔离沙盘";
  $("#strategy").disabled = !!receipt;
  renderCheckpoint();
  $("#subtitle").textContent =
    `${state.customer.first_name} ${state.customer.last_name}　·　订单 ${order.order_id}　·　共 ${order.items.length} 件商品`;
  const thread = $("#thread");
  thread.innerHTML = state.messages
    .map(
      (m) => `<div class="msg ${m.role}">
    ${m.role === "user" ? '<span class="avatar">我</span>' : '<img src="/static/mark.svg" alt="">'}
    <div><small>${m.role === "user" ? "我" : "回环助手"}</small><div class="bubble">${esc(m.text)}</div></div></div>`,
    )
    .join("");
  thread.scrollTop = thread.scrollHeight;
  $("#send").hidden = !!receipt;
  const shortcuts = [];
  if (receipt) {
    shortcuts.push(
      state.scope === "shared"
        ? btn("switch", "新建会话", "outline")
        : btn("reset", icon("refresh") + "再演示一次", "outline"),
      btn("replay", "重复提交测试", "outline"),
    );
  } else {
    if (!p.pressures) shortcuts.push(btn("coffee", "换咖啡机", "chip"));
    if (!p.min_cpu) shortcuts.push(btn("laptop", "升级笔记本", "chip"));
    if (p.min_cpu) shortcuts.push(btn("removeLaptop", "电脑先不换了", "chip"));
    if (!p.min_cpu && !p.pressures) shortcuts.push(btn("both", "两件一起换", "chip"));
    if (!p.payment && (p.min_cpu || p.pressures)) shortcuts.push(btn("gift", "用礼品卡", "chip"));
    if (low_balance && p.payment !== "credit_card") shortcuts.push(btn("credit", "改用信用卡", "chip"));
    if (!preview && (p.min_cpu || p.pressures)) shortcuts.push(btn("again", "重新报价", "chip"));
    if (preview?.issues.length || state.handoff) shortcuts.push(btn("handoff", "转人工", "chip"));
    if (p.min_cpu && p.pressures && !low_balance) shortcuts.push(btn("edit", "修改条件", "chip"));
  }
  $("#suggestions").innerHTML = state.blocks.length
    ? btn("withdraw", "查看待核对条件", "chip") + btn("handoff", "转人工", "chip")
    : shortcuts.join("");
  renderPlan(receipt || preview, !!receipt);
  $("#status").innerHTML = `<span class="dot">${receipt ? "已申请换货" : "已签收"}</span>
    <span>订单写入 <b>${writes}</b> 次</span>${state.handoff ? '<span class="badge">待人工协助</span>' : ""}`;
  $("#tools").innerHTML =
    receipt || capabilities.pilot
      ? btn("trace", "查看操作记录 " + icon("next"))
      : `
     <span>模拟变化</span>
     ${btn("stockout", "商品缺货", "outline", !preview?.lines.length)}
     ${btn("low_balance", "余额不足", "outline", low_balance)}
     ${btn("restore", "恢复数据", "bare", !unavailable.length && !low_balance)}`;
}

function spec(opts) {
  if (opts.pressure)
    return esc(
      [opts.pressure, opts.capacity, opts.type === "capsule" ? "胶囊款" : opts.type].join(" · "),
    );
  return esc(
    [
      opts.processor,
      opts.ram,
      opts.storage,
      opts["screen size"]?.replace("-inch", " 英寸"),
      opts.color === "space grey" ? "深空灰" : opts.color === "black" ? "黑色" : opts.color,
    ]
      .filter(Boolean)
      .join(" · "),
  );
}
function thumb(kind) {
  return `<img class="thumb ${kind}" src="/static/${kind}.svg" alt="">`;
}
function item(i, editable = false) {
  const kind = i.new_options.pressure ? "coffee" : "laptop";
  return `<div class="item">${thumb(kind)}<div class="body">
      <div class="row"><h3>${esc(i.name)}</h3><span class="price">${delta(i.delta_cents)}</span></div>
      <div class="spec">${spec(i.new_options)}</div>
      <div class="row"><span class="muted">${money(i.old_cents)} → ${money(i.new_cents)}</span>
        ${editable ? btn(kind === "coffee" ? "removeCoffee" : "removeLaptop", "移除") : ""}</div>
      <div class="reason muted">${esc(i.reason)}</div>
    </div></div>`;
}
function renderPlan(plan, done) {
  $(".version").textContent = plan ? (done ? "已提交" : "预览") + " v" + plan.version : "";
  let details = "";
  if (done) details += '<div class="success">申请已受理 · 本次只登记换货申请，不扣款。</div>';
  if (!done && (state.low_balance || state.unavailable.length))
    details += `<div class="warning">演示条件已改变 · ${[state.low_balance ? "礼品卡余额为零" : "", state.unavailable.length ? "部分规格缺货" : ""].filter(Boolean).join("，")}。确认时会再次核对。</div>`;
  if (state.blocks.length) {
    $(".version").textContent = "等待核对";
    $("#plan").innerHTML =
      '<div class="warning">本轮修改未生效，已暂停报价和确认。</div>' +
      blockList() +
      btn("evidence", "查看原话与字段对照 " + icon("next"));
    $("#checkout").innerHTML =
      '<p class="muted">撤回未采纳的要求后，保留上次已核实的条件。仍需重新报价。</p><div class="actions">' +
      btn("handoff", "转人工", "outline") +
      btn("withdraw", "核对并撤回", "primary") +
      "</div>";
    return;
  }
  if (plan) {
    details += plan.lines.map((i) => item(i, !done)).join("");
    if (plan.issues?.length)
      details += `<div class="warning">${plan.issues.map(esc).join("<br>")}</div>`;
  } else {
    details += '<p class="muted">从已签收的商品中选择，或在对话中描述要求。</p>';
    for (const src of state.order.items.filter((i) => ["Espresso Machine", "Laptop"].includes(i.name))) {
      const kind = src.name === "Laptop" ? "laptop" : "coffee";
      details += `<div class="item">${thumb(kind)}<div class="body">
        <div class="row"><h3>${names[src.name]}</h3>${btn(kind, "＋ 添加", "chip")}</div>
        <div class="spec">${spec(src.options)}</div>
        <p class="reason">原价 ${money(Math.round(src.price * 100))}</p></div></div>`;
    }
  }
  $("#plan").innerHTML = details;
  const amount = plan?.lines.length ? money(Math.abs(plan.total_cents)) : "—";
  const card = state.payments.find((c) => c.id === plan?.payment_method_id);
  $("#checkout").innerHTML = `
    <div class="payment">${icon("card")}付款方式 <span>${esc(plan?.payment_label || "待选择")}</span>
      ${card?.source === "gift_card" ? "余额 " + money(card.balance_cents) : ""}
      ${done ? "" : btn("edit", "修改")}</div>
    <div class="row"><b>${plan?.total_cents < 0 ? "应退差价" : "需补差价"} · ${plan?.lines.length || 0} 件</b><span class="total"><small>USD</small>${amount}</span></div>
    ${
      done
        ? `<div class="actions">${btn("receipt", "查看申请回执", "primary")}</div>
    <div class="hint">申请号 ${esc(plan.request_id.slice(0, 12))}</div>`
        : `
    <div class="actions">${btn("edit", icon("edit") + "编辑清单", "outline")}
      ${btn("confirm", "确认换货 " + icon("next"), "primary", !plan?.can_confirm)}</div>
    <div class="hint">${icon("shield")}每单仅可申请一次，请先列全所有换货商品。</div>`
    }`;
}
function modal(title, content) {
  $("#dialog-title").textContent = title;
  $("#content").innerHTML = content;
  dialog.showModal();
  $("#content").scrollTop = 0;
}
function review(done = false) {
  const plan = state.receipt || state.preview;
  pendingVersion = plan.version;
  modal(
    done ? "换货申请回执" : "确认本次换货",
    `
    <div class="row"><b>${esc(plan.order_id)}</b><span class="badge">v${plan.version} · ${plan.lines.length} 件</span></div>
    ${plan.lines.map((i) => item(i) + `<small>原规格 ${spec(i.old_options)}<br>商品编号 ${esc(i.old_item_id)} → ${esc(i.new_item_id)}</small>`).join("")}
    <div class="row"><h3>${esc(plan.payment_label)}</h3><b>${plan.total_cents >= 0 ? "补款" : "应退"} ${money(Math.abs(plan.total_cents))}</b></div>
    ${
      done
        ? `<div class="success">已提交换货申请 · 订单写入 ${state.writes} 次</div><small>${esc(plan.request_id)}<br>${esc(new Date(plan.at).toLocaleString("zh-CN"))}</small>`
        : `
      <div class="warning">一笔订单只能申请一次换货。提交后无法追加商品。这里只更改模拟订单，不会扣款。</div>
      <div class="actions">${btn("close", "返回修改", "outline")}${btn("submit", "已列全，确认提交", "primary")}</div>`
    }`,
  );
}
function editForm() {
  const p = state.preferences;
  modal(
    "编辑换货清单",
    `<form id="edit">
    <p>不换的商品可留空。提交修改会作废之前的清单。</p>
    <label>咖啡机 · 压力顺序（bar）<input name="pressures" placeholder="如 8, 9, 7" maxlength="50" value="${(p.pressures || []).join(", ")}"></label>
    <label>笔记本 · 最低处理器规格<select name="cpu">
      <option value="">不换笔记本</option>
      ${[3, 5, 7, 9].map((n) => `<option value="${n}" ${n === p.min_cpu ? "selected" : ""}>最便宜的 i${n} 或更高配置</option>`).join("")}</select></label>
    <label>付款方式<select name="payment">
      <option value="">暂不选择</option>
      ${state.payments.map((c) => `<option value="${c.source}" ${p.payment === c.source ? "selected" : ""}>${esc(c.label)} ${c.balance_cents != null ? " · 余额 " + money(c.balance_cents) : ""}</option>`).join("")}</select></label>
    <div class="form-message" role="alert"></div>
    <div class="actions">${btn("close", "取消", "outline")}<button class="primary" type="submit">更新预览</button></div></form>`,
  );
  $("#edit").onsubmit = async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    const pressures = f
      .get("pressures")
      .trim()
      .split(/[,，、\s]+/)
      .filter(Boolean)
      .map(Number);
    if (pressures.length > 8 || pressures.some((n) => !Number.isInteger(n) || n < 1 || n > 99)) {
      $("#edit .form-message").textContent = "请输入最多 8 个 1 到 99 之间的整数，用逗号隔开。";
      return;
    }
    dialog.close();
    await post("preview", {
      order_id: state.order.order_id,
      pressures: pressures.length ? [...new Set(pressures)] : null,
      min_cpu: Number(f.get("cpu")) || null,
      payment: f.get("payment") || null,
    });
  };
}

document.addEventListener("click", async (e) => {
  const action = e.target.closest("button")?.dataset.action;
  if (!action) return;
  if (action === "pausePlan") return stopRun();
  if (busy) return;
  if (Object.hasOwn(demo, action)) return sendText(demo[action]);
  if (action === "sync") return syncOrder();
  if (action === "switch") return newSession();
  if (action === "evidence") return showEvidence();
  if (action === "planInfo") return showPlan();
  if (action === "oneStep") return runSteps(false);
  if (action === "continuous") return runSteps(true);
  if (action === "resumePlan") return post("plan/resume", { run_id: state.plan.run_id });
  if (action === "withdraw") {
    withdrawal = { version: state.version, block_ids: state.blocks.map((b) => b.id), confirmed: true };
    return modal(
      "撤回以下未采纳的要求",
      blockList() +
        '<p>同时撤回本轮未采纳的付款和商品改动。若仍想保留这些条件，请返回并选择转人工。</p><div class="actions">' +
        btn("close", "保留要求", "outline") +
        btn("withdrawNow", "确认撤回", "primary") +
        "</div>",
    );
  }
  if (action === "withdrawNow") {
    dialog.close();
    return post("resolve", withdrawal);
  }
  if (action === "close") dialog.close();
  if (action === "edit") editForm();
  if (action === "order")
    modal(
      "原订单 · " + state.order.order_id,
      `<p>以下是签收时的 ${state.order.items.length} 件商品。演示仅开放咖啡机和笔记本换货。</p>` +
        state.order.items
          .map(
            (
              i,
            ) => `<div class="log"><div class="row"><h3>${esc(names[i.name] || i.name)}</h3>${money(Math.round(i.price * 100))}</div>
      <small>${esc(i.item_id)} · ${i.options.pressure || i.options.processor ? spec(i.options) : "本次保持不变"}</small></div>`,
          )
          .join(""),
    );
  if (action === "trace")
    modal(
      "操作记录",
      `<p>当前演示 · 有效写入 ${state.writes} 次 · 最近 60 条，最新在前</p>` +
        [...state.events]
          .reverse()
          .map(
            (ev) => `<div class="log"><div class="row">
       <h3>${esc(labels[ev.operation] || ev.operation)} · ${esc(outcomes[ev.outcome] || ev.outcome)}</h3>
       <span class="badge">写入 ${ev.writes} 次</span></div>
       <div class="muted">${esc(new Date(ev.at).toLocaleTimeString("zh-CN"))} · v${ev.version} · ${ev.elapsed_ms} ms ${ev.engine ? " · " + esc(ev.engine) : ""}${ev.retry ? " · 幂等重试" : ""}</div>
       <small>${esc(ev.request_id)}</small>${eventInfo(ev)}</div>`,
          )
          .join(""),
    );
  if (action === "confirm") review();
  if (action === "receipt") review(true);
  if (action === "submit" || action === "replay") {
    dialog.close();
    const ok = await post("confirm", {
      confirmed: true,
      version: action === "replay" ? state.receipt.version : pendingVersion,
    });
    if (ok && action === "replay") notify("已返回原回执，订单仍只写入 1 次。");
    if (ok && action === "submit") review(true);
  }
  if (action === "reset")
    modal(
      "重置演示",
      `<p>清空本轮对话和预览，恢复模拟订单、库存和余额，保留已核验身份。其他会话不受影响。</p>
      <div class="actions">${btn("close", "取消", "outline")}${btn("doReset", "确定重置", "primary")}</div>`,
    );
  if (action === "doReset") {
    dialog.close();
    if (await post("reset")) {
      $("textarea").value = "";
      notify("已重置，可以重新开始。");
    }
  }
  if (["stockout", "low_balance", "restore"].includes(action) && (await post("simulate", { action }))) {
    notify(action === "restore" ? "数据已恢复，可重新报价。" : "已模拟变化，确认时会重新核验。");
  }
});
$("#verify").onsubmit = async (e) => {
  e.preventDefault();
  if ($("#scope").value !== state.scope && !(await newSession($("#scope").value))) return;
  await post("verify", Object.fromEntries(new FormData(e.target)));
};
$("#send").onsubmit = async (e) => {
  e.preventDefault();
  const input = $("textarea");
  const text = input.value.trim();
  if (text && (await sendText(text))) input.value = "";
  input.focus();
};
$("textarea").onkeydown = (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    $("#send").requestSubmit();
  }
};
async function start() {
  const health = (capabilities = await request("/health"));
  if (!health.planner) {
    $("#strategy").hidden = true;
    $("#strategy").value = "fixed";
  } else {
    const strategy = $("#strategy");
    const saved = sessionStorage.getItem("retail-strategy");
    if (["fixed", "agent", "auto"].includes(saved)) strategy.value = saved;
    strategy.onchange = () => sessionStorage.setItem("retail-strategy", strategy.value);
  }
  if (health.pilot) {
    $("#scope").value = "shared";
    $("#scope").disabled = true;
  }
  $("#mode").textContent = { offline: "离线演示", veadk: "VeADK 模式", openai: "兼容模型模式" }[
    health.mode
  ];
  const sid = sessionStorage.getItem("retail-session");
  if (sid) {
    try {
      return render(await request("/api/sessions/" + encodeURIComponent(sid)));
    } catch (error) {
      if (error.status !== 404) throw error;
    }
  }
  render(await request("/api/sessions", { scope: $("#scope").value }));
}
start().catch(() => {
  $("#problem").hidden = false;
  $("#problem").textContent = "未能连接本地服务，请检查服务是否启动并刷新此页。";
});

const toolName = {
  order: "读取签收订单",
  payment: "查询付款方式",
  coffee: "查询咖啡机库存",
  laptop: "比较笔记本配置",
  alternatives: "查看备选卡",
  quote: "核对总差价",
  handoff: "转人工",
};
const planStatus = {
  running: "查询中",
  paused: "已暂停",
  changed: "条件变化",
  budget: "预算已用完",
  clarify: "需要补充条件",
  handoff: "待人工处理",
  awaiting_confirmation: "等您确认",
  confirmed: "已确认",
};
const sources = {
  agreement: "原话与模型一致",
  rule_recovery: "原文规则补全",
  rules: "原文规则",
  form: "手动编辑",
  blocked: "已暂停",
};
function blockList() {
  return state.blocks
    .map(
      (b) =>
        '<div class="log"><b>' +
        esc(b.label) +
        "</b><blockquote>" +
        esc(b.text) +
        "</blockquote><p>" +
        esc(b.reason) +
        "</p></div>",
    )
    .join("");
}
function readable(value, key) {
  if (value == null) return "未指定";
  if (key === "payment" && ["gift_card", "credit_card"].includes(value))
    return value === "gift_card" ? "礼品卡" : "信用卡";
  if (Array.isArray(value)) return esc(value.join(" → ") + " bar");
  if (key === "min_cpu" && typeof value === "number") return "i" + value + " 或更高";
  return esc(value);
}
function showEvidence() {
  const rows = state.reviews
    .slice()
    .reverse()
    .map((r) => {
      const fields = r.fields
        .map(
          (f) =>
            '<section class="field"><b>' +
            esc(f.label) +
            "</b><blockquote>" +
            esc(f.fragment) +
            "</blockquote><dl>" +
            [
              ["原值", f.old],
              ["提议", f.proposed],
              ["原文核对", f.observed],
              ["本轮后", f.final],
            ]
              .map(([k, v]) => "<dt>" + k + "</dt><dd>" + readable(v, f.field) + "</dd>")
              .join("") +
            "</dl></section>",
        )
        .join("");
      return (
        '<details class="evidence"><summary>v' +
        r.version +
        " · " +
        esc(sources[r.basis] || r.basis) +
        " · " +
        esc(r.engine) +
        "</summary>" +
        "<p>" +
        esc(r.text) +
        "</p>" +
        fields +
        r.issues.map((i) => '<div class="warning">' + esc(i.reason) + "</div>").join("") +
        "</details>"
      );
    });
  modal(
    "字段与原话对照",
    rows.length
      ? "<p>最近 20 轮，未采纳的提议不会改变原值。</p>" + rows.join("")
      : "<p>收到换货要求后，这里会列出原话、解析提议与实际采纳的值。</p>",
  );
  if (rows.length) $("#content details").open = true;
}
function eventInfo(event) {
  const detail = event.step || event.review;
  let line = event.model
    ? "<p>" +
      esc(event.model) +
      " · " +
      (event.prompt_tokens == null
        ? "用量未上报"
        : "输入 " + event.prompt_tokens + " / 输出 " + event.completion_tokens + " 词元") +
      "</p>"
    : "";
  if (event.error)
    line += '<p class="warning">' + esc(event.error) + (event.will_retry ? " · 自动重试" : "") + "</p>";
  if (detail)
    line +=
      "<details><summary>" +
      esc(event.step ? toolName[event.step.tool] : "查看本轮字段") +
      "</summary><pre>" +
      esc(JSON.stringify(detail, null, 2)) +
      "</pre></details>";
  return line;
}
function renderCheckpoint() {
  const el = $("#checkpoint"),
    p = state.plan;
  el.hidden = !p || !!state.receipt;
  if (el.hidden) return;
  const last = p.steps.at(-1);
  const brief = last
    ? toolName[last.tool] +
      (last.arguments.pressure ? " " + last.arguments.pressure + " bar" : "") +
      (last.output.status === "missing" ? " · 无匹配" : "")
    : "等待第一次决策";
  let commands = btn("planInfo", p.steps.length + " 步 · " + planStatus[p.status]);
  if (p.status === "running") {
    if (!driving && !p.lease) commands += btn("oneStep", "下一步") + btn("continuous", "连续查询");
    commands += btn("pausePlan", "暂停", "outline");
  }
  if (p.status === "paused") commands += btn("resumePlan", "恢复查询", "outline");
  el.innerHTML =
    '<div class="checkpoint-row">' +
    commands +
    "</div><small>" +
    esc(brief) +
    " · " +
    (p.prompt_tokens + p.completion_tokens) +
    " 词元</small>";
}
function showPlan() {
  const p = state.plan;
  modal(
    "只读查询轨迹",
    "<p>" +
      esc(planStatus[p.status]) +
      " · 模型请求 " +
      p.calls +
      " / " +
      p.limits.calls +
      " 次 · 重试 " +
      p.retries +
      " 次</p>" +
      "<p>已计量 " +
      (p.prompt_tokens + p.completion_tokens) +
      " 词元 · 已用预算 " +
      (p.active_ms / 1000).toFixed(2) +
      " 秒 · " +
      esc(p.reason) +
      "</p>" +
      state.events
        .filter((e) => e.operation === "plan_step" && e.run_id === p.run_id)
        .map(
          (e) =>
            '<div class="log"><b>第 ' +
            e.attempt +
            " 次决策 · " +
            esc(e.step ? toolName[e.step.tool] : "未执行工具") +
            "</b><p>可选操作 " +
            e.allowed.map((key) => toolName[key]).join("、") +
            "</p><small>决策 " +
            e.model_ms +
            " ms · 工具 " +
            (e.step?.tool_ms ?? 0) +
            " ms</small>" +
            eventInfo(e) +
            "</div>",
        )
        .join(""),
  );
}
async function newSession(scope = capabilities.pilot ? "shared" : "sandbox") {
  try {
    const next = await request("/api/sessions", { scope });
    $("#scope").value = scope;
    $("textarea").value = "";
    $(".form-message").textContent = "";
    render(next);
    return true;
  } catch (e) {
    notify(e.message);
    return false;
  }
}
async function syncOrder() {
  try {
    render(await request(path()));
    notify("已同步最新订单。");
  } catch (e) {
    notify(e.message);
  }
}
async function sendText(text) {
  const strategy = $("#strategy").value;
  const ok = await post("message", {
    text,
    strategy: strategy === "fixed" ? "fixed" : "agent",
    auto: false,
  });
  if (ok && strategy === "auto" && state.plan?.status === "running") await runSteps(true);
  return ok;
}
async function runSteps(auto) {
  const id = state.plan.run_id;
  driving = true;
  renderCheckpoint();
  try {
    do {
      if (!(await post("plan/step", { run_id: id }))) break;
    } while (auto && driving && state.plan?.run_id === id && state.plan.status === "running");
  } finally {
    driving = false;
    renderCheckpoint();
  }
}
async function stopRun() {
  driving = false;
  const id = state.plan?.run_id;
  if (!id) return;
  try {
    render(await request(path() + "/plan/stop", { run_id: id }));
  } catch (e) {
    notify(e.message);
  }
}
