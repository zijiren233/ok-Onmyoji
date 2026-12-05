"""组队大厅导航 Mixin（TeamHubNavigator）：庭院底栏「组队」→ 大厅左列选目标 → 创建队伍/智能匹配。

交互机制（实测定论）：
- 大厅左列项分有/无二级菜单，标识=项右侧箭头（155/164-166）；
- 某项二级展开时，点其他左列项=先收起当前二级、需再点一次才选中（164→167 实证）——
  本组件用「点击→复核标题→再点一次」吸收该机制，不依赖展开态显式检测；
- 二级不收起则左列无法滚动 → 滚动前尽力收起（标题前缀定位当前选中项）；
  若仍收不起，滑动无变化按到底保守处理，宁可失败不误点；
- 先在左列选中目标再开「创建队伍」弹窗=三列继承预选（157→158→159 御魂实证）；
  大厅直开弹窗落默认值 探索（困难）/第一章/1（156）→ create_team 必校验预选继承，
  不继承即取消弹窗并失败（失败即败，绝不拿默认值建队）；
- 权限三选默认已勾「不公开(仅邀请)」（156/159 实证：OCR 读出 ✅ 前缀 conf 0.982、
  蓝勾像素占比 0.6354、「所有人」圆点 0.0）→ 只在未勾时补点一次并复核；
- 智能匹配：选中目标后底行出现「自动匹配/智能匹配」钮
  （186 石距/187 年兽/188 金币/189 经验=自动匹配，166 御魂=智能匹配），点击后游戏
  **自动回到主页**并弹顶部匹配横幅（190：项名标题+「前方约有N排队……」+ X 取消钮），
  匹配成功自动进协战房间；点 X 取消匹配（有无确认弹窗 NEEDS LIVE，按全游戏确认弹窗
  同版式容错处理）。年兽无「创建队伍」（187 底行创建队伍置灰），只能走匹配。

页面几何（1920x1080 归一化，tools/ocr_audit.py 真实引擎实测，spec 存 agentL/agentP）：
- 庭院底栏「组队」：文字中心 (0.356,0.931) conf 0.998（154）；模板 Home_Team
  （154 裁片三件套登记，79/88 跨皮同位 0.999/0.919，48 探索图负样本 0.491）；
- 大厅：左列项 x 0.113-0.284（155 七项 y 0.217-0.827 节距 0.102；158 滚动态实证
  最低可见 经验妖怪 0.815/金币妖怪 0.908；186 左列实测 年兽 0.536/石距 0.639
  conf 1.0）；二级列 x 0.305-0.474（158/166 御魂六层 y 0.273-0.741）；当前选中
  标题 y 0.214（158「御魂悲鸣」/167 收起态标题仍在；186「石距」/187「年兽」同位
  conf 1.0）；
- 底行按钮带（y 0.87 一线）：「创建队伍」随底行按钮数
  变位——全部选中 (0.837,0.868)（155/158/166/167）；石距四钮位 (0.685,0.869)
  （186：刷新 0.392/自动匹配 0.541/创建队伍 0.685/自动轮换 0.869）；年兽三钮位
  (0.837,0.869)（187：自动匹配 0.617，创建队伍置灰不可用）；匹配按钮框
  (0.44,0.80,0.76,0.94) 对 186-189/166 全命中、155 负样本不误触（agentP audit）；
- 创建弹窗（156/159）：标题 (0.499,0.156) conf 1.0；三列选中行 y≈0.414-0.418
  （156=探索（困难）/第一章/1 默认值；159=御魂/悲鸣/1 已继承）；「✅不公开（仅邀请）」
  (0.678,0.705)；创建 (0.684,0.821)；取消 (0.313,0.821)；
- 匹配横幅：横幅带 (0.28,0.01,0.71,0.17)，标题=目标项名
  （190「经验妖怪」(0.36,0.047) conf 1.0），副行「前方约有0排队......」(0.401,0.099)
  conf 0.889；X 取消钮亮 X 中心 (0.662,0.075)（190 像素实测）；点匹配后主页还有
  「开始自动匹配」toast (0.5,0.333) conf 1.0（190，一闪而过只作日志旁证）。

NEEDS LIVE（如实标注）：
- 「点选中项收起二级」的收起/再展开切换行为（用户口述可行，无收起前庭院御魂帧）；
- 权限未勾选态（现有素材全部默认已勾）→ 补点后的复核分支未实证；
- 左列更多项（日轮之陨以下）与二级列可滚动项（探索章节 >6 章）的滚动表现；
- 石距/年兽的匹配横幅版式（190 只实证经验妖怪横幅，项名标题复用同框判据）；
- 点 X 取消匹配是否弹确认弹窗（按全游戏确认弹窗同版式容错，未实测）。
"""
import re
import time

from src.tasks.mixins.navigation import HomeNavMixin


class TeamHubNavigator:
    """组队大厅通用能力：open_hub / select_target / scroll_column / create_team / auto_match。

    纯机制 Mixin（不声明任何配置，配置归属各业务任务，见 AGENTS §2）；只依赖
    框架原语 ocr/wait_ocr/wait_click_ocr/wait_click_feature/wait_until/ocr_and_click/
    click_box/click_relative/box_of_screen/_swipe/sleep/snapshot/log_*/info_set/frame。
    """

    # ── 庭院底栏「组队」入口 ──
    DOCK_TEAM_BOX = (0.32, 0.88, 0.42, 0.99)      # OCR 框：组队文字（中心 0.356,0.931 conf 0.998）
    DOCK_TEAM_TPL_BOX = (0.28, 0.80, 0.42, 1.0)   # Home_Team 模板搜索框（裁片落位 0.325-0.380 框内命中）
    DOCK_HANDLE_POS = (0.94, 0.89)                # 底栏收起时的卷轴手柄（navigation.In_Home 同款先例；
                                                  # 量测记录保留，点击已改走 HomeNavMixin.DOCK_HANDLE_RECT）
    # ── 大厅页 ──
    HUB_TITLE_BOX = (0.03, 0.02, 0.20, 0.12)      # 页顶「组队」标题（0.102,0.059 conf 1.0）
    # 「创建队伍」按钮随底行按钮数变位：全部/御魂/年兽三钮位 (0.837,0.868)（155/158/166/187），
    # 石距四钮位 (0.685,0.869)（conf 1.0）→ 框加宽到 x0 0.60 盖两态
    # （186/166 双态 audit PASS，'自动匹配/智能匹配/自动轮换' 均不误触创建队伍正则）
    CREATE_TEAM_BOX = (0.60, 0.80, 0.95, 0.94)
    LEFT_COL_BOX = (0.12, 0.17, 0.29, 0.97)       # 左玩法列（x0 0.12 避开左下「同心队」贴纸）
    SUB_COL_BOX = (0.30, 0.23, 0.48, 0.81)        # 二级列（158/166 御魂六层 y 0.273-0.741）
    TITLE_BOX = (0.28, 0.16, 0.62, 0.245)         # 选中标题（0.379,0.214；y1 0.245 避开二级首项 y0.268）
    # ── 智能匹配 ──
    AUTO_MATCH_TIMEOUT = 120                      # 默认匹配等待上限（秒），调用方可用 wait= 覆盖
    MATCH_BUTTON_BOX = (0.44, 0.80, 0.76, 0.94)   # 底行匹配按钮（186 石距 0.541 / 187-189 0.617 /
                                                  # 166 御魂智能匹配 0.616 全命中；155 负样本不误触）
    MATCH_BUTTON_PATTERN = '自动匹配|智能匹配'      # 御魂叫「智能匹配」，其余玩法叫「自动匹配」
    MATCH_BANNER_BOX = (0.28, 0.01, 0.71, 0.17)   # 主页顶部匹配横幅带（横幅 x 0.274-0.713）
    MATCH_BANNER_PATTERN = '排[队隊]|前方约有'      # 横幅副行「前方约有0排队......」（190 conf 0.889）；
                                                  # 排队/前方约有为横幅专属文案，公告/货币数字不误触
                                                  # （155/176 负样本 audit 不命中）
    MATCH_BANNER_CLOSE_POS = (0.662, 0.075)       # 横幅 X 取消钮（190 亮 X 像素实测中心；量测记录保留，
                                                  # 点击已改走下方 MATCH_BANNER_CLOSE_RECT）
    MATCH_BANNER_CLOSE_RECT = (0.652, 0.065, 0.672, 0.085)  # 同钮的矩形随机点击口径
    MATCH_CONFIRM_BAND = (0.31, 0.50, 0.69, 0.79)  # 取消匹配确认弹窗按钮带（全游戏确认弹窗同版式口径，
                                                  # 出现才点，未实测 NEEDS LIVE）
    BANNER_APPEAR_WAIT = 15                       # 点匹配后等横幅出现/直接进房的时间（秒）
    BANNER_GONE_GRACE = 8                         # 横幅消失（进房动画/结算跳转）后再等房间的宽限（秒）
    # ── 创建队伍弹窗 ──
    DLG_TITLE_BOX = (0.38, 0.12, 0.62, 0.20)      # 弹窗标题「创建队伍」（0.499,0.156 conf 1.0）
    PRESELECT_BAND = (0.23, 0.385, 0.77, 0.44)    # 三列选中行（156 默认值 / 159 已继承，y 0.414-0.418）
    PRIVATE_BOX = (0.57, 0.66, 0.80, 0.75)        # 「✅不公开（仅邀请）」（0.678,0.705 conf 0.982）
    PRIVATE_CHECK_PATCH = (0.588, 0.686, 0.610, 0.720)  # 蓝勾色块（选中 0.6354 / 所有人圆点 0.0）
    CREATE_BTN_BOX = (0.60, 0.76, 0.76, 0.88)     # 「创建」（0.684,0.821）
    CANCEL_BTN_BOX = (0.24, 0.76, 0.40, 0.88)     # 「取消」（0.313,0.821）
    ROOM_TITLE_BOX = (0, 0, 0.18, 0.10)           # 房间「协战队伍」（石距房间同位实测；
                                                  # 193 audit conf 1.0 center 0.122,0.057）
    # 房间落位判据与基类 invitation() 同款（协战队伍标题）
    ROOM_TITLE_PATTERN = '协战|队伍'
    # OCR 形近字变体（实测）：158 标题/二级列与 166 标题把「虚无」读作繁体「虛无」
    # （166 标题实测 conf 0.918『御魂虛无』，全等/无变体正则必漏）；且读法在 虚无/虛无
    # 间摆动（53/158=虛无 0.75、166=虚无 0.814），补 无→[无無] 防第三种简繁混排读法
    # （各大厅项名均不含「无」，无副作用）
    CHAR_VARIANTS = {'虚': '[虚虛]', '无': '[无無]'}

    # ---------- 对外流程 ----------

    def open_hub(self):
        """庭院底栏「组队」进组队大厅（154→155）：Home_Team 模板主链 + OCR 兜底双链。

        双链全落空=底栏多半收起，点右缘卷轴手柄展开后再试（In_Home 同款先例）；
        已点中「组队」但页验失败多为加载慢，只重试页验不再点手柄（展开态点手柄
        是否收起底栏无实证，不盲点）。以页顶「组队」标题 + 右下「创建队伍」双信号
        页验（conf 均 1.0）。成功后停留在大厅页，失败留证返回 False。"""
        touched = False
        for attempt in range(3):
            if attempt == 1 and not touched:
                # 复用 HomeNavMixin 的手柄矩形随机口径（类限定引用，不依赖混入方的 MRO）
                self.click_rect_random(HomeNavMixin.DOCK_HANDLE_RECT, after_sleep=1)
            if self.wait_click_feature('Home_Team', threshold=0.8,
                                       box=self.box_of_screen(*self.DOCK_TEAM_TPL_BOX),
                                       raise_if_not_found=False, time_out=1.5, after_sleep=1.5):
                touched = True
                self.info_set("步骤", "进入组队大厅")
            elif self.ocr_and_click(['组队'], box=self.box_of_screen(*self.DOCK_TEAM_BOX),
                                    time_out=1.5, after_sleep=1.5):
                touched = True
                self.log_info('OCR 兜底点击底栏「组队」')
                self.info_set("步骤", "进入组队大厅")
            else:
                continue
            if self._wait_hub_page():
                return True
        self.snapshot('组队大厅-庭院底栏进不去')
        return False

    def select_target(self, item, sub_item=None):
        """大厅左列点选目标（有二级项继续点子项），点击后以标题复核选中态。

        标题判据（158/164/165/166/167 五态实测）：标题=当前选中「主项+子项」
        （如「御魂悲鸣」，无分隔空格），收起态仍在 → 目标项选中复核以标题为准；
        选中态暖黄背景 r-b 实测 96-129、未选中 30-39 可作备用色判据（agentL report）。
        首次点击后复核失败=多半只是收起了别的二级，再点一次；
        目标不在可视列时先尽力收起二级再滚动（二级不收起列无法滚动）。失败留证返回 False。
        """
        for _attempt in range(3):
            hit = self._find_column_item(item, self.LEFT_COL_BOX)
            if hit is None:
                self._collapse_open_submenu()
                if not self.scroll_column():
                    break  # 已到底仍无目标
                continue
            self.click_box(hit, after_sleep=0.8)
            if not self._target_confirmed(item, None):
                continue  # 首击可能只收起了其他二级（164→167），复核失败就再点
            if sub_item is None or self._click_sub_item(sub_item):
                if self._target_confirmed(item, sub_item):
                    return True
        self.snapshot(f'组队大厅-选不中目标{item}{sub_item or ""}')
        return False

    def scroll_column(self, max_swipes=1):
        """左列下滚翻页（默认一页）；滑动前后列文字无变化=到底（Wanted 翻页/寮结界
        149-151 同口径）。返回 True=列表滚动过（可能还有下一页，调用方可继续滚），
        False=无变化（到底或被二级挡住）。

        前置约束：二级未收起则列无法滚动——调用方应先 _collapse_open_submenu；
        若二级仍开着，滑动无变化会被按到底保守返回 False（宁可失败不误点）。"""
        for _ in range(max_swipes):
            before = self._column_signature()
            self._swipe(0.20, 0.82, 0.20, 0.28, 0.5)
            self.sleep(0.6)
            if self._column_signature() == before:
                return False
        return True

    def create_team(self, item, sub_item=None):
        """点「创建队伍」→ 校验弹窗继承预选（156 默认值 vs 159 继承实证）→ 复核
        「不公开(仅邀请)」→ 点创建 → 等「协战队伍」房间（55/114）。任一步失败留证
        返回 False（失败即败；预选未继承时点取消收起弹窗再返回，大厅页保持干净）。"""
        if not self.wait_click_ocr(match=re.compile('创建队伍'),
                                   box=self.box_of_screen(*self.CREATE_TEAM_BOX),
                                   raise_if_not_found=False, time_out=4, after_sleep=1):
            self.snapshot('组队大厅-找不到创建队伍按钮')
            return False
        if not self.wait_ocr(match=re.compile('创建队伍'), box=self.box_of_screen(*self.DLG_TITLE_BOX),
                             raise_if_not_found=False, time_out=4):
            self.snapshot('组队大厅-创建队伍弹窗未打开')
            return False
        band = self._norm(self._ocr_text(self.PRESELECT_BAND))
        # 继承校验与 _target_confirmed 同口径（形近字变体正则）：「虚无」读法在
        # 虚无/虛无间摆动实测（166 标题=虛 0.946 / 二级列=虚 0.856），原文 not-in
        # 判定会把读作「虛无」的已继承选中行误判为未继承 → 点取消建队失败（审计 A-F1）
        inherited = bool(self._name_regex(item).search(band)) and (
            sub_item is None or bool(self._name_regex(sub_item).search(band)))
        if not inherited:
            self.log_warning(f'弹窗未继承预选（当前选中行：{band}）')
            self.snapshot(f'组队大厅-弹窗未继承预选{item}{sub_item or ""}')
            self.ocr_and_click(['取消'], box=self.box_of_screen(*self.CANCEL_BTN_BOX),
                               time_out=2, after_sleep=0.8)
            return False
        if not self._private_confirmed():
            self.log_info('权限未勾「不公开」，补点一次')
            self.ocr_and_click(['不公开', '仅邀请'], box=self.box_of_screen(*self.PRIVATE_BOX),
                               time_out=2, after_sleep=0.6)
            if not self._private_confirmed():
                self.snapshot('组队大厅-权限设不上不公开')
                return False
        if not self.ocr_and_click(['创建'], box=self.box_of_screen(*self.CREATE_BTN_BOX),
                                  time_out=4, after_sleep=1.5):
            self.snapshot('组队大厅-找不到创建按钮')
            return False
        if not self.wait_ocr(match=re.compile(self.ROOM_TITLE_PATTERN),
                             box=self.box_of_screen(*self.ROOM_TITLE_BOX),
                             raise_if_not_found=False, time_out=8):
            self.snapshot('组队大厅-创建后未进房间')
            return False
        self.log_info('已进入协战房间')
        return True

    def auto_match(self, item, sub_item=None, wait=None, on_selected=None):
        """智能匹配：大厅选目标 → 点底行「自动匹配/智能匹配」→ 回主页等匹配横幅
        （190）→ 轮询进房（「协战队伍」标题，55/114/193 同框）→ 进房返回 True；
        等待超时（wait 秒，默认 AUTO_MATCH_TIMEOUT=120）点横幅 X 取消并返回 False。
        匹配成功进房后的后续（邀请/开打）由调用方接手。

        - 匹配按钮双文案（186/187/188/189「自动匹配」、166 御魂「智能匹配」）一个
          正则覆盖；底行无匹配按钮时（如 155「全部」态）点击失败留证返回 False；
        - on_selected：目标选中后、点匹配按钮前的可选钩子（如石距的大厅「自动轮换」
          开关按钮只在选中石距的大厅页出现；YoukaiCardMixin 的 `_hub_badge_veto`
          角标否决也走这里）。钩子置位 `_attempts_exhausted`（今日已打完）时
          匹配在此中止返回 False，由调用方循环消费标记按完成收工（2026-12 幂等定版）；
        - 横幅出现前先查房间（秒匹配进房的竞态）；横幅消失给 BANNER_GONE_GRACE 秒
          进房动画宽限，宽限内无房间信号按匹配异常中断留证返回 False，不空等超时；
        - 超时取消：点 X → 容错确认弹窗 → 复核横幅消失，失败补点一次
          仍留证（横幅残留会污染后续流程，必须如实报告）。
        NEEDS LIVE：石距/年兽横幅版式（190 只实证经验妖怪，判据复用排队文案框）；
        X 取消的确认弹窗（同版式容错）。
        """
        if wait is None:
            wait = self.AUTO_MATCH_TIMEOUT
        if not self.open_hub():
            return False
        if not self.select_target(item, sub_item):
            return False
        if on_selected is not None:
            on_selected()
            # 入场幂等否决（2026-12 定版）：钩子置位收工标记=今日已打完，
            # 不再点「自动匹配」（标记由调用方循环消费后按完成收工）
            if getattr(self, '_attempts_exhausted', False):
                self.log_info('入场检查否决匹配（今日次数已用完）')
                return False
        self.info_set("步骤", "自动匹配")
        if not self.wait_click_ocr(match=re.compile(self.MATCH_BUTTON_PATTERN),
                                   box=self.box_of_screen(*self.MATCH_BUTTON_BOX),
                                   raise_if_not_found=False, time_out=4, after_sleep=2):
            self.snapshot(f'组队大厅-找不到匹配按钮{item}{sub_item or ""}')
            return False
        self.log_info(f'已点击「自动匹配」，等待匹配横幅（上限 {wait:g} 秒）')

        def _room():
            return bool(self.ocr(match=re.compile(self.ROOM_TITLE_PATTERN),
                                 box=self.box_of_screen(*self.ROOM_TITLE_BOX)))

        def _banner():
            return bool(self.ocr(match=re.compile(self.MATCH_BANNER_PATTERN),
                                 box=self.box_of_screen(*self.MATCH_BANNER_BOX)))

        # 横幅出现窗口：先查房间（秒匹配竞态）与「今日已打完」toast（角标识别失败
        # 时的兜底，YoukaiCardMixin._attempts_toast_veto；御魂等未混入任务无此方法
        # 自动跳过），横幅一直不出现按异常留证失败
        _toast_veto = getattr(self, '_attempts_toast_veto', None)
        appear_deadline = time.time() + self.BANNER_APPEAR_WAIT
        while True:
            if _room():
                self.log_info('匹配成功（未等横幅直接进房）')
                return True
            if _banner():
                break
            if _toast_veto is not None and _toast_veto():
                self.log_info('入场检查否决匹配（toast：今日次数已用完）')
                return False
            if time.time() >= appear_deadline:
                self.snapshot(f'自动匹配-横幅未出现{item}{sub_item or ""}')
                self.log_warning('点击匹配后未见匹配横幅（页面可能异常）')
                # 横幅在才点 X 取消，不在不盲点（页面位置未知）
                return self._cancel_match() if _banner() else False
            self.sleep(0.5)

        # 主等待：房间信号=成功；横幅消失=给进房动画宽限；toast 兜底；到点取消
        deadline = time.time() + wait
        grace_at = None
        while True:
            if _room():
                self.log_info('匹配成功进入协战房间')
                return True
            if _banner():
                grace_at = None
            elif grace_at is None:
                grace_at = time.time() + self.BANNER_GONE_GRACE
            elif time.time() >= grace_at:
                self.snapshot(f'自动匹配-横幅消失且未进房{item}{sub_item or ""}')
                self.log_warning('匹配横幅消失且未进入房间（匹配可能被服务端中断）')
                return False
            if _toast_veto is not None and _toast_veto():
                self.log_info('入场检查否决匹配（toast：今日次数已用完）')
                return False
            if time.time() >= deadline:
                self.log_warning(f'匹配等待 {wait:g} 秒超时，取消匹配')
                return self._cancel_match()
            self.sleep(0.5)

    def _cancel_match(self):
        """点匹配横幅 X 取消匹配，容错确认弹窗并复核横幅消失。"""
        self.click_rect_random(self.MATCH_BANNER_CLOSE_RECT, after_sleep=1)
        # 全游戏确认弹窗同版式（§1 定论）：出现「确定/确认」才点，未弹直接过（NEEDS LIVE）
        if self.ocr_and_click(['确定', '确认'], box=self.box_of_screen(*self.MATCH_CONFIRM_BAND),
                              time_out=2, after_sleep=0.8):
            self.log_info('取消匹配确认弹窗已确认')
        if self.wait_until(lambda: not self.ocr(match=re.compile(self.MATCH_BANNER_PATTERN),
                                                box=self.box_of_screen(*self.MATCH_BANNER_BOX)),
                           time_out=3, settle_time=0, raise_if_not_found=False):
            self.log_info('已取消匹配（横幅消失）')
            return False
        self.click_rect_random(self.MATCH_BANNER_CLOSE_RECT, after_sleep=1)
        if not self.ocr(match=re.compile(self.MATCH_BANNER_PATTERN),
                        box=self.box_of_screen(*self.MATCH_BANNER_BOX)):
            self.log_info('补点一次后取消匹配（横幅消失）')
            return False
        self.snapshot('自动匹配-取消后横幅仍在')
        self.log_warning('取消匹配后横幅仍未消失，匹配可能仍在后台进行')
        return False

    # ---------- 内部步骤 ----------

    def _wait_hub_page(self, time_out=6):
        """页验：页顶「组队」标题 + 右下「创建队伍」双信号（conf 均 1.0）。"""
        return bool(self.wait_until(
            lambda: (self.ocr(match=re.compile('组队'), box=self.box_of_screen(*self.HUB_TITLE_BOX))
                     and self.ocr(match=re.compile('创建队伍'),
                                  box=self.box_of_screen(*self.CREATE_TEAM_BOX))),
            time_out=time_out, settle_time=0, raise_if_not_found=False))

    def _find_column_item(self, item, box):
        """在指定列 OCR 找目标项，返回首个命中框（框架按 y 排序）；无命中返回 None。"""
        hits = self.ocr(match=self._name_regex(item), box=self.box_of_screen(*box)) or []
        return hits[0] if hits else None

    def _still_in_room(self):
        """房间存活判据：左上「协战队伍」标题（55/114/191/193 同框实测 conf 1.0）。
        匹配连战循环的散房判定与建队路收尾共用（2026-12 连战定版单源）。"""
        return bool(self.ocr(match=re.compile(self.ROOM_TITLE_PATTERN),
                             box=self.box_of_screen(*self.ROOM_TITLE_BOX)))

    def _click_sub_item(self, sub_item, retries=2):
        """在二级列点选子项；列未展开/子项未出现时短暂重试（面板展开动画）。"""
        hit = None
        for _ in range(retries):
            hit = self._find_column_item(sub_item, self.SUB_COL_BOX)
            if hit is not None:
                break
            self.sleep(0.5)
        if hit is None:
            return False
        self.click_box(hit, after_sleep=0.8)
        return True

    def _target_confirmed(self, item, sub_item):
        """标题复核选中态：标题含主项（有子项时再含子项，容忍形近字变体）。"""
        text = self._norm(self._ocr_text(self.TITLE_BOX))
        if not text:
            return False
        if not self._name_regex(item).search(text):
            return False
        return sub_item is None or bool(self._name_regex(sub_item).search(text))

    def _collapse_open_submenu(self):
        """尽力收起已展开的二级（点当前选中主项自己收起；167=收起后标题仍在）。

        标题格式=「主项子项」，去空格/括号后前缀匹配左列项名
        定位主项；标题为「全部」或匹配不到主项（如主项已滚出可视列）时不点击。
        NEEDS LIVE：无「收起前庭院御魂帧」实测样本，收起/再展开的切换行为未实证——本方法
        只做尽力收起，select_target 的点击-复核链可吸收误展开（再点一次即重选）。"""
        title = self._norm(self._ocr_text(self.TITLE_BOX))
        if not title or title == '全部':
            return False
        hits = self.ocr(box=self.box_of_screen(*self.LEFT_COL_BOX)) or []
        best = None
        for h in hits:
            name = self._norm(h.name or '')
            if len(name) >= 2 and title.startswith(name) and (best is None or len(name) > len(self._norm(best.name or ''))):
                best = h
        if best is None:
            return False
        self.click_box(best, after_sleep=0.6)
        return True

    def _column_signature(self):
        """左列指纹：命中文字 + 归一化中心坐标元组（到底判定=滑动前后指纹不变）。"""
        frame = getattr(self, 'frame', None)
        h, w = frame.shape[:2] if frame is not None else (1, 1)
        hits = self.ocr(box=self.box_of_screen(*self.LEFT_COL_BOX)) or []
        return tuple((round((b.x + b.width / 2) / w, 3), round((b.y + b.height / 2) / h, 3), b.name)
                     for b in hits)

    def _private_confirmed(self, box=None, patch=None):
        """「不公开(仅邀请)」已勾复核：OCR ✅ 前缀为主（conf 0.982），
        蓝勾像素占比兜底（选中 0.6354 / 「所有人」圆点 0.0，阈 0.30）。
        box/patch 可传弹窗自有几何（如经验/金币妖怪 163 两列弹窗版式），缺省用
        三列弹窗（156/159）类常量。
        未勾选态未实测（NEEDS LIVE）：补点分支只靠文字命中触发。"""
        hits = self.ocr(match=re.compile('不公开|仅邀请'),
                        box=self.box_of_screen(*(box or self.PRIVATE_BOX))) or []
        if not hits:
            return False
        if any('✅' in (b.name or '') or '☑' in (b.name or '') or '√' in (b.name or '') for b in hits):
            return True
        return self._blue_patch_checked(patch)

    def _blue_patch_checked(self, patch=None):
        """蓝勾色块占比判定（b>r+40 且 b>90；选中 0.6354 / 未选圆点 0.0）；
        patch=归一化 (x1,y1,x2,y2)，缺省三列弹窗蓝勾色块类常量。"""
        frame = getattr(self, 'frame', None)
        if frame is None:
            return False
        fh, fw = frame.shape[:2]
        x1, y1, x2, y2 = patch or self.PRIVATE_CHECK_PATCH
        patch = frame[int(y1 * fh):int(y2 * fh), int(x1 * fw):int(x2 * fw)].astype(int)
        if patch.size == 0:
            return False
        b, r = patch[..., 0], patch[..., 2]
        return bool((((b > r + 40) & (b > 90)).mean()) > 0.30)

    def _ocr_text(self, box):
        """框内全量 OCR 拼接文本（match=None 全读，框架单帧语义）。"""
        hits = self.ocr(box=self.box_of_screen(*box)) or []
        return ''.join(b.name or '' for b in hits)

    @classmethod
    def _norm(cls, text):
        """标题/列文字归一化：去空白与全半角括号（155 左列『探索 （困难)』与
        164 标题『探索（困难）第二十八章』括号/空格形态不一致，实测需归一后比对）。"""
        return re.sub(r'[\s（）()·]', '', text or '')

    @classmethod
    def _name_regex(cls, name):
        """目标名正则：套用实测形近字变体（虚→[虚虛]）。"""
        return re.compile(''.join(cls.CHAR_VARIANTS.get(ch, re.escape(ch)) for ch in name))
