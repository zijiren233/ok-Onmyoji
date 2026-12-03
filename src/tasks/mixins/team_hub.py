"""组队大厅导航 Mixin（TeamHubNavigator）：庭院底栏「组队」→ 大厅左列选目标 → 创建队伍。

交互机制（用户 2026-12-03 实测定论 + 素材实证）：
- 大厅左列项分有/无二级菜单，标识=项右侧箭头（155/164-166）；
- 某项二级展开时，点其他左列项=先收起当前二级、需再点一次才选中（164→167 实证）——
  本组件用「点击→复核标题→再点一次」吸收该机制，不依赖展开态显式检测；
- 二级不收起则左列无法滚动（用户实测）→ 滚动前尽力收起（标题前缀定位当前选中项）；
  若仍收不起，滑动无变化按到底保守处理，宁可失败不误点；
- 先在左列选中目标再开「创建队伍」弹窗=三列继承预选（157→158→159 御魂实证）；
  大厅直开弹窗落默认值 探索（困难）/第一章/1（156）→ create_team 必校验预选继承，
  不继承即取消弹窗并失败（失败即败，绝不拿默认值建队）；
- 权限三选默认已勾「不公开(仅邀请)」（156/159 实证：OCR 读出 ✅ 前缀 conf 0.982、
  蓝勾像素占比 0.6354、「所有人」圆点 0.0）→ 只在未勾时补点一次并复核。

页面几何（1920x1080 归一化，tools/ocr_audit.py 真实引擎实测，spec 存 agentL）：
- 庭院底栏「组队」：文字中心 (0.356,0.931) conf 0.998（154）；模板 Home_Team
  （154 裁片三件套登记，79/88 跨皮同位 0.999/0.919，48 探索图负样本 0.491）；
- 大厅：左列项 x 0.113-0.284（155 七项 y 0.217-0.827 节距 0.102；158 滚动态实证
  最低可见 经验妖怪 0.815/金币妖怪 0.908）；二级列 x 0.305-0.474（158/166 御魂
  六层 y 0.273-0.741）；当前选中标题 y 0.214（158「御魂悲鸣」/167 收起态标题仍在）；
  「创建队伍」按钮 (0.837,0.868)（155/158/166/167 四态同位）；
- 创建弹窗（156/159）：标题 (0.499,0.156) conf 1.0；三列选中行 y≈0.414-0.418
  （156=探索（困难）/第一章/1 默认值；159=御魂/悲鸣/1 已继承）；「✅不公开（仅邀请）」
  (0.678,0.705)；创建 (0.684,0.821)；取消 (0.313,0.821)。

NEEDS LIVE（无实拍、如实标注）：
- 「点选中项收起二级」的收起/再展开切换行为（用户口述可行，无收起前庭院御魂帧）；
- 权限未勾选态（现有素材全部默认已勾）→ 补点后的复核分支未实证；
- 左列更多项（日轮之陨以下）与二级列可滚动项（探索章节 >6 章）的滚动表现。
"""
import re


class TeamHubNavigator:
    """组队大厅通用导航能力：open_hub / select_target / scroll_column / create_team。

    纯机制 Mixin（不声明任何配置，配置归属各业务任务，见 AGENTS §2）；只依赖
    框架原语 ocr/wait_ocr/wait_click_ocr/wait_click_feature/wait_until/ocr_and_click/
    click_box/click_relative/box_of_screen/_swipe/sleep/snapshot/log_*/info_set/frame。
    """

    # ── 庭院底栏「组队」入口（154 实测）──
    DOCK_TEAM_BOX = (0.32, 0.88, 0.42, 0.99)      # OCR 框：组队文字（中心 0.356,0.931 conf 0.998）
    DOCK_TEAM_TPL_BOX = (0.28, 0.80, 0.42, 1.0)   # Home_Team 模板搜索框（裁片落位 0.325-0.380 实测框内命中）
    DOCK_HANDLE_POS = (0.94, 0.89)                # 底栏收起时的卷轴手柄（navigation.In_Home 同款先例）
    # ── 大厅页（155/158/164-167 实测）──
    HUB_TITLE_BOX = (0.03, 0.02, 0.20, 0.12)      # 页顶「组队」标题（0.102,0.059 conf 1.0）
    CREATE_TEAM_BOX = (0.72, 0.80, 0.95, 0.94)    # 「创建队伍」按钮（0.837,0.868 四态同位）
    LEFT_COL_BOX = (0.12, 0.17, 0.29, 0.97)       # 左玩法列（x0 0.12 避开左下「同心队」贴纸）
    SUB_COL_BOX = (0.30, 0.23, 0.48, 0.81)        # 二级列（158/166 御魂六层 y 0.273-0.741）
    TITLE_BOX = (0.28, 0.16, 0.62, 0.245)         # 选中标题（0.379,0.214；y1 0.245 避开二级首项 y0.268）
    # ── 创建队伍弹窗（156/159 实测）──
    DLG_TITLE_BOX = (0.38, 0.12, 0.62, 0.20)      # 弹窗标题「创建队伍」（0.499,0.156 conf 1.0）
    PRESELECT_BAND = (0.23, 0.385, 0.77, 0.44)    # 三列选中行（156 默认值 / 159 已继承，y 0.414-0.418）
    PRIVATE_BOX = (0.57, 0.66, 0.80, 0.75)        # 「✅不公开（仅邀请）」（0.678,0.705 conf 0.982）
    PRIVATE_CHECK_PATCH = (0.588, 0.686, 0.610, 0.720)  # 蓝勾色块（选中 0.6354 / 所有人圆点 0.0）
    CREATE_BTN_BOX = (0.60, 0.76, 0.76, 0.88)     # 「创建」（0.684,0.821）
    CANCEL_BTN_BOX = (0.24, 0.76, 0.40, 0.88)     # 「取消」（0.313,0.821）
    ROOM_TITLE_BOX = (0, 0, 0.18, 0.10)           # 房间「协战队伍」（55/114 实拍；基类 invitation 同款框）
    # 房间落位判据与基类 invitation() 同款（协战队伍标题，55/114 实拍）
    ROOM_TITLE_PATTERN = '协战|队伍'
    # OCR 形近字变体（实测）：158 标题/二级列与 166 标题把「虚无」读作繁体「虛无」
    # （166 标题实测 conf 0.918『御魂虛无』，全等/无变体正则必漏）
    CHAR_VARIANTS = {'虚': '[虚虛]'}

    # ---------- 对外流程 ----------

    def open_hub(self):
        """庭院底栏「组队」进组队大厅（154→155）：Home_Team 模板主链 + OCR 兜底双链。

        双链全落空=底栏多半收起，点右缘卷轴手柄展开后再试（In_Home 同款先例）；
        已点中「组队」但页验失败多为加载慢，只重试页验不再点手柄（展开态点手柄
        是否收起底栏无实证，不盲点）。以页顶「组队」标题 + 右下「创建队伍」双信号
        页验（155 实测 conf 均 1.0）。成功后停留在大厅页，失败留证返回 False。"""
        touched = False
        for attempt in range(3):
            if attempt == 1 and not touched:
                self.click_relative(*self.DOCK_HANDLE_POS, after_sleep=1)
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
        首次点击后复核失败=多半只是收起了别的二级（用户实测机制），再点一次；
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

        前置约束（用户实测）：二级未收起则列无法滚动——调用方应先 _collapse_open_submenu；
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
        if self._norm(item) not in band or (sub_item and self._norm(sub_item) not in band):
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

    # ---------- 内部步骤 ----------

    def _wait_hub_page(self, time_out=6):
        """155 页验：页顶「组队」标题 + 右下「创建队伍」双信号（155 实测 conf 均 1.0）。"""
        return bool(self.wait_until(
            lambda: (self.ocr(match=re.compile('组队'), box=self.box_of_screen(*self.HUB_TITLE_BOX))
                     and self.ocr(match=re.compile('创建队伍'),
                                  box=self.box_of_screen(*self.CREATE_TEAM_BOX))),
            time_out=time_out, settle_time=0, raise_if_not_found=False))

    def _find_column_item(self, item, box):
        """在指定列 OCR 找目标项，返回首个命中框（框架按 y 排序）；无命中返回 None。"""
        hits = self.ocr(match=self._name_regex(item), box=self.box_of_screen(*box)) or []
        return hits[0] if hits else None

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
        """尽力收起已展开的二级（用户实测：点当前选中主项自己收起；167=收起后标题仍在）。

        标题格式=「主项子项」（158/164/166/167 实测），去空格/括号后前缀匹配左列项名
        定位主项；标题为「全部」或匹配不到主项（如主项已滚出可视列）时不点击。
        NEEDS LIVE：无「收起前庭院御魂帧」实拍，收起/再展开的切换行为未实证——本方法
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

    def _private_confirmed(self):
        """「不公开(仅邀请)」已勾复核：OCR ✅ 前缀为主（156/159 实测 conf 0.982），
        蓝勾像素占比兜底（选中 0.6354 / 「所有人」圆点 0.0，阈 0.30）。
        未勾选态无实拍（NEEDS LIVE）：补点分支只靠文字命中触发。"""
        hits = self.ocr(match=re.compile('不公开|仅邀请'),
                        box=self.box_of_screen(*self.PRIVATE_BOX)) or []
        if not hits:
            return False
        if any('✅' in (b.name or '') or '☑' in (b.name or '') or '√' in (b.name or '') for b in hits):
            return True
        return self._blue_patch_checked()

    def _blue_patch_checked(self):
        """蓝勾色块占比判定（b>r+40 且 b>90；选中 0.6354 / 未选圆点 0.0，156/159 实测）。"""
        frame = getattr(self, 'frame', None)
        if frame is None:
            return False
        fh, fw = frame.shape[:2]
        x1, y1, x2, y2 = self.PRIVATE_CHECK_PATCH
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
        """目标名正则：套用实测形近字变体（虚→[虚虛]，158/166 实证）。"""
        return re.compile(''.join(cls.CHAR_VARIANTS.get(ch, re.escape(ch)) for ch in name))
