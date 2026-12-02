# 野生动物追踪与研究系统

生态学家、野外考察队员和数据分析师共同追踪野生动物活动轨迹，记录行为观测数据，分析种群迁徙规律后按研究周期汇总报告。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/photo_pickup.py  影像取件/交付核对专用接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   ├── app/services/photo_pickup.py  授信领取与幂等凭据
│   ├── app/services/pickup_policy.py 片号解析、交付判断、佐证校验
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 物种登记 | `species_register` | 物种档案 | 物种名称、保护等级、分布区域 |
| 追踪设备 | `tracking_device` | 设备档案 | 设备编号、设备类型、佩戴对象 |
| 位置记录 | `location_record` | 位置数据 | 设备编号、经纬度、海拔高度 |
| 行为观测 | `behavior_observe` | 观测记录 | 观测对象、行为类型、起止时间 |
| 栖息地调查 | `habitat_survey` | 调查数据 | 调查区域、植被类型、水源距离 |
| 种群普查 | `population_census` | 普查记录 | 普查区域、目标物种、调查方法 |
| 迁徙路线 | `migration_track` | 迁徙路径 | 追踪个体、起点区域、途经区域 |
| 救护记录 | `rescue_record` | 救护档案 | 救护对象、发现地点、伤病情況 |
| 遗传样本 | `genetic_sample` | 样本档案 | 样本编号、来源个体、样本类型 |
| 巡护记录 | `patrol_record` | 巡护日志 | 巡护路线、巡护人员、发现情况 |
| 影像档案 | `photo_archive` | 影像记录 | 拍摄对象、拍摄地点、影像类型 |
| 研究成果 | `research_output` | 研究产出 | 成果标题、研究主题、作者团队 |
| 威胁评估 | `threat_assessment` | 评估报告 | 评估对象、威胁类别、威胁程度 |
| 装备管理 | `equipment_mgmt` | 装备档案 | 装备名称、装备类型、购入日期 |
| 公众宣教 | `public_education` | 宣教资料 | 资料名称、宣教主题、目标受众 |
| 合作项目 | `cooperation_project` | 项目档案 | 项目名称、合作机构、项目周期 |
| 数据分析 | `data_analysis` | 分析记录 | 分析主题、数据来源、分析方法 |
| 年度总结 | `annual_summary` | 总结报告 | 报告年份、覆盖物种、主要发现 |
| 取件授权 | `photo_pickup_grant` | 取件授权 | 授权编号、片号、关联稿件、状态 |
| 取件凭据 | `photo_pickup` | 取件凭据 | 取件号、片号、授权编号、领取人 |
| 素材使用申请 | `photo_use_request` | 素材使用申请 | 申请编号、关联稿件、片号、状态 |
| 发表佐证 | `research_evidence` | 发表佐证 | 佐证编号、稿件编号、片号、取件号 |

## 影像取件授权与发表佐证

影像档案中的原片可按稿件授权给合作方取件。授权状态只有「有效 / 已撤销」，
撤销只拦截**此后发起**的领取；已经实际完成的交付及其取件凭据保留，仍可回查当时的
授权范围、用途与领取人。撤销与领取在同一个 sqlite 写事务（`BEGIN IMMEDIATE`）里
完成判断与落盘，两笔并发请求会被串行化，不会出现“撤销已生效却仍取得原片”的半状态。

- 领取幂等：请求携带 `幂等键`，响应丢失后重试会按原领取记录返回同一张凭据；
  同一片号已经实际交付后，不同幂等键也不会再生成第二张凭据，一次真实交付只算一次。
- 一个片号一次交付：取件凭据只记录实际收到的片号，未送出的片号不会被记成已领取。
- 授权按原片隔离：撤销甲片授权不影响乙片的有效授权与已领取凭据。
- 发表佐证：只接受**属于本稿**、且**实际收到**的取件；借用另一篇稿的有效取件会被拒绝，
  申请过但尚未交付的片号（例如甲片）不会计入本稿刊登。

两个入口读到同一份交付状态：

| 入口 | 接口 |
| --- | --- |
| 影像档案（按片核对） | `GET /api/photo-pickup/photo/{id}/delivery` |
| 研究成果（按稿核对） | `GET /api/photo-pickup/output/{id}/delivery` |
| 发表后回查 | `GET /api/photo-pickup/output/{id}/evidence` |
| 按原片领取 | `POST /api/photo-pickup/photo/{id}/claim` |
| 从稿件领取 | `POST /api/photo-pickup/output/{id}/claim` |

影像档案页面上的「关闭取件授权 / 确认合作方领取」动作，以及研究成果页面上的素材核验面板
也调用同一套服务，保证不同入口的业务判断一致。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
