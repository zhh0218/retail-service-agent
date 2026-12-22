// Read-only playback of saved local API events. No changes to the separate exercise below.
(() => {
  let key = "fallback",
    index = 0;
  const titles = {
    interpret: "核对顾客原话",
    payment: "查询付款方式",
    order: "读取已签收订单",
    coffee: "查找咖啡机库存",
    quote: "生成只读报价",
  };
  function present() {
    const rows = measuredTraces[key],
      row = rows[index];
    const show = {
      interpret: () =>
        row.problems.length
          ? row.problems.join(" ") + " 本轮没有生成可确认的报价。"
          : "已核对压力偏好和付款方式。下一步可查订单或卡余额。",
      payment: () => row.result.label + "可用余额 " + money(row.result.balance_cents) + "，还没有扣款。",
      order: () => row.args.order_id + " 已签收。接下来可按核实的压力查找同款商品。",
      coffee: () => row.args.pressure + " bar · " + row.result,
      quote: () => "需补 " + money(row.result) + "。到此停止，等待人工确认。",
    };
    $("turn").textContent = "“" + rows[0].text + "”";
    $("operation").textContent =
      index + 1 + " / " + rows.length + "　" + titles[row.tool] + " · " + row.elapsed_ms + " ms";
    $("observation").textContent = show[row.tool]();
    $("measurement").textContent = JSON.stringify(row, null, 2);
    $("prior").disabled = index === 0;
    $("next").disabled = index === rows.length - 1;
    for (const b of document.querySelectorAll("[data-case]"))
      b.setAttribute("aria-pressed", String(b.dataset.case === key));
  }
  for (const b of document.querySelectorAll("[data-case]"))
    b.onclick = () => {
      key = b.dataset.case;
      index = 0;
      present();
    };
  $("prior").onclick = () => {
    index--;
    present();
  };
  $("next").onclick = () => {
    index++;
    present();
  };
  present();
})();
