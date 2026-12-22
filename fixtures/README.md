# 演示数据来源

`demo.json` 是 Sierra Research 公开的 [τ²-Bench 零售模拟数据库](https://github.com/sierra-research/tau2-bench/blob/9daa383b5fe51615248e320759c86a9e100ba5fa/data/tau2/domains/retail/db.json) 的裁剪副本。原始 JSON 的 SHA-256 为 `413a65160adbdb5fde0ffc0015c49b6d70250b10c18128de169b597af7766765`。沿用 [MIT 许可](LICENSE.tau2)。姓名、邮编、卡号标识、商品、库存和金额均为模拟数据。

提取过程只读取 db.json，按模拟用户定位已签收订单。保留姓名、邮箱、邮编和付款方式，五件原商品，以及咖啡机和笔记本两个产品的全部规格。省略街道、运单和其他订单。未复制评测问题、答案动作或标准差价。SKU 和价格均由运行时算法选择、计算。

在仓库根执行 `python scripts/extract_demo.py --check` 将逐字段验证裁剪副本。首次需要网络下载固定版本的 db.json，缓存于 .data。去掉 `--check` 可重建文件。服务运行不需要下载或访问 .data。
