# HealthZIP 4.23 验收材料

产品与测试见 [401b4e61](https://github.com/DonJonMao/apple/commit/401b4e6109a95e2b7bac29284c808e2bfd8a7618)。[验收报告](acceptance.md)记录的是提交前的本地测试，基线为 `6560095c`。根据后续要求，产品与验收材料已分开提交。

- 直接在 GitHub 查阅[逐项结论](acceptance.md)、[独立产品审阅](review.md)和[复验步骤](replay.md)。
- 要查看交互对照，请将本目录完整保存在本地，用浏览器打开 [index.html](index.html)。[原文库](library.html)提供合成案例的报告全文和下载。
- 在本目录运行 `sha256sum -c manifest.sha256` 和 `python3 -B scripts/audit_delivery.py` 可核验文件和验收记录。

验收使用独立合成数据和受控回答。仓库版对 90 份诊断记录中的本机账号、主机名或临时目录路径做了替换，并重新计算本目录清单。签发对象、下载原文、截图、补丁和产品代码保持原有字节。签发对象里的隔离测试目录是生成时的元数据，不依赖该目录即可离线查看。

本地原始交付包 `HealthZIP_4.23_delivery.zip` 的 SHA-256 为 `e29430a2fab25fd095bb8b4166bfcd465964f0dd1d1ac5d74fc3d3147fae6324`，包内原始清单的 SHA-256 为 `4baf0b9cb6b43fb324930027216e2d52e87c385d2fd3f483af1a21678c05b0d6`。大包仅保存在本地。
