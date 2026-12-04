import re
import time
from src.tasks.BaseOmjTask import BaseOmjTask


class UtilizeTask(BaseOmjTask):
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
阴阳寮结界日常两段（均可开关）：①结界挂卡——收自己结界卡的奖励并续挂
同类型卡；②结界蹭卡（寄养）——把式神寄养到好友/跨区的太鼓/斗鱼结界（同卡种 6 星优先）。
## 要点
- 卡种与优先级由配置决定：放卡规则（续挂卡种）、寄养页签优先（好友/跨区）、
  寄养规则（太鼓/斗鱼优先）、结界卡类型（检测范围）。
- 挂卡前识别结界卡剩余时间，供定时任务参考。
- 寄养目标最多尝试 4 次查找（未找到则下拉刷新）；找到后「进入结界」→ 放置式神 → 确定 → 返回自己结界。"""
    FLOW_CHART = [
        ("start", "启动：日常-寄养"),
        ("step", "回主页 → 阴阳寮 → 结界入口（模板优先，OCR「结界」兜底）"),
        ("dec", "结界挂卡开启?", [
            ("是", [
                ("step", "进结界 → 收取挂卡奖励"),
                ("step", "再进挂卡页 → 识别右盘倒计时", "结界卡还在 → OCR 剩余时间记日志 → 完成（旧 UI「位置」列已废，149-151 实测）"),
                ("step", "卡已用完 → 「全部」筛选 → 按配置卡种（太鼓/斗鱼）排序"),
                ("step", "识别「结界寄养」（上四星标记）→ 点寄养位 → 确定"),
                ("step", "Cancel_Old 取下旧卡"),
            ]),
            ("否", [
                ("step", "跳过激活段"),
            ]),
        ]),
        ("dec", "结界蹭卡（寄养）开启?", [
            ("是", [
                ("step", "点「寄养」→ 智能放入清经验满的式神 → 选择寄养式神"),
                ("step", "按配置切页签：好友/跨区（寄养页签优先决定先后）"),
                ("loop", "最多 4 次查找（含下拉刷新）", [
                    ("step", "find_feature 按优先级找目标卡", "同卡种 6 星优先（Shop_Kaiko_6/Douyu_6 在前）"),
                    ("dec", "找到目标卡?", [
                        ("是", [
                            ("step", "点卡 → 「进入|结界」→ 确认寄养页面 → 放置 → 确定"),
                            ("step", "返回自己结界"),
                        ]),
                        ("否", [
                            ("step", "下拉刷新再找", "该页签没有 → 换下一个页签"),
                        ]),
                    ]),
                ]),
            ]),
            ("否", [
                ("step", "跳过寄养段"),
            ]),
        ]),
        ("step", "Back_Home"),
        ("end", "结束"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-寄养"

        self.default_config.update({
            "KekkaiActivation": False,
            "KekkaiUtilize": False,
            "Card Rule": "太鼓",
            "UtilizeConfig": "好友优先",
            "UtilizeRule": "太鼓优先",
            "UtilizeTarget":"只检测太鼓",
        })
        self.config_description.update({
            "KekkaiActivation": "结界挂卡段：收取自己结界卡的挂卡奖励，卡已用完时按「放卡规则」续挂同类型卡",
            "KekkaiUtilize": "结界蹭卡（寄养）段：把式神寄养到好友/跨区的目标结界卡（最多 4 次查找含下拉刷新）",
            "Card Rule": "挂卡续挂的卡种（太鼓/斗鱼），同时是寄养段同卡种 6 星优先的判卡基线",
            "UtilizeConfig": "优先搜索好友寄养还是跨区寄养。",
            "UtilizeRule": "优先选择哪一种结界卡。",
            "UtilizeTarget": "搜索时检测哪些结界卡。",
        })
        self.config_type.update({
            "UtilizeConfig": {
                "type": "drop_down",
                "options": ["好友优先", "跨区优先"],
            },
            "UtilizeRule": {
                "type": "drop_down",
                "options": ["斗鱼优先", "太鼓优先"],
            },
            "UtilizeTarget": {
                "type": "drop_down",
                "options": ["都检测", "只检测斗鱼", "只检测太鼓"],
            },
            "Card Rule": {
                "type": "drop_down",
                "options": ["太鼓", "斗鱼"],
            },
        })

    def run(self):
        self._humanize_reset()
        t0 = time.time()
        try:
            if not self.in_home_and_back():
                self.log_warning("回主页失败")
                return False
            if not self.Utilize_page():
                self.log_warning("进入结界页失败")
                return False
            if self.config.get("KekkaiActivation"):
                if not self.KekkaiActivation():
                    return False

            if self.config.get("KekkaiUtilize"):
                if not self.KekkaiUtilize():
                    return False
            self.Back_Home()
            return True
        finally:
            self.log_summary(t0, "结界小结")

    def _extract_kekkai_time(self, ocr_results):
        """从 OCR 结果中提取结界卡剩余时间并记日志（原 kekkai_expire_time 属性
        无任何读取方，「定时任务」消费从未接线，属死字段已删）。"""
        for r in ocr_results:
            m = re.search(r'\d{2}:\d{2}:\d{2}', r.name)
            if m:
                self.log_info(f"寄养剩余时间: {m.group()}")
                return
        self.log_warning("未能从 OCR 结果中提取到时间")


    def Utilize_page(self):
        if not self.wait_click_feature('YinYang_Lodge', threshold=0.7,
                                        box=self.B('YinYang_Lodge'),
                                        raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_warning("找不到YinYang_Lodge")
        self.info_set("步骤", "进入YinYang_Lodge")

        if not self.wait_click_feature('Utilize_Kekkai', threshold=0.7,
                                        box=self.box_of_screen(0.82, 0.84, 0.9, 0.99),
                                        raise_if_not_found=False, time_out=6, after_sleep=1):
            if not (text := self.ocr_and_click(['结界'],
                                  box=self.box_of_screen(0.66, 0.84, 1, 1), time_out=6)):

                self.log_warning("找不到Utilize_Kekkai")
                return False
            else:
                self.log_info(f"OCR: {text}")
        self.info_set("步骤", "进入Utilize_Kekkai")


        self.sleep(1)
        return True

    def KekkaiActivation(self):
        if not self.wait_feature('Kekkai_Activation', threshold=0.7,
                                        box=self.box_of_screen(0.67, 0.36, 0.75, 0.59),
                                        raise_if_not_found=False, time_out=6):
            self.log_warning("找不到Kekkai_Activation")
            return False
        self.log_info("进入结界")
        self.sleep(0.5)
        self.click_relative(0.72, 0.27)
        self.log_info("收取奖励")
        if not self.wait_click_feature('Kekkai_Activation', threshold=0.7,
                                       box=self.box_of_screen(0.67, 0.36, 0.75, 0.59),
                                       raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_warning("没有进入挂卡")
        if not self.wait_ocr(match=re.compile("结界"),
                         time_out=6,
                         box=self.box_of_screen(0.45, 0.05, 0.56, 0.13),
                         raise_if_not_found=False,
                         ):
            self.log_warning("没有进入挂卡页面")
        self.sleep(0.5)
        # 「结界卡还在」判定：旧 UI 的「位置」列已不存在（149-151 实测全帧无该词，误判会导致
        # 在挂的卡被重挂路径白白替换）；改识别右盘当前挂卡的剩余倒计时 HH:MM:SS
        # （149 实测「斗鱼 20:56:57」@y≈0.38，时间文本落在下方专用提取框内）
        if self.wait_ocr(match=re.compile(r'\d{2}:\d{2}:\d{2}'),
                         box=self.box_of_screen(0.52, 0.33, 0.82, 0.50),
                         raise_if_not_found=False, time_out=3):
            self.log_info("结界卡还在")
            if text := self.ocr(box=self.box_of_screen(0.63, 0.36, 0.8, 0.41)):
                # 从 OCR 结果中提取时间 (HH:MM:SS)
                self._extract_kekkai_time(text)
            return True

        if not self.wait_click_ocr(match=re.compile("升序"),
                         time_out=2,
                         box=self.box_of_screen(0.13, 0.12, 0.42, 0.22),
                         raise_if_not_found=False,):
            self.log_info("降序")
        if self.wait_click_ocr(match=re.compile("全部"),
                                   time_out=2,
                                   box=self.box_of_screen(0.13, 0.12, 0.42, 0.22),
                                   raise_if_not_found=False, ):
            # NEEDS LIVE：下拉展开态无实拍——该框平时与卡片列表区重叠（150 列表态框内
            # 全是卡片文本），依赖点「全部」后下拉确实展开于此，实机复核一次展开位置
            self.wait_click_ocr(match=re.compile(self.config["Card Rule"]),
                                time_out=3,
                                box=self.box_of_screen(0.28, 0.21, 0.41, 0.61),
                                raise_if_not_found=False, )
            self.sleep(1)
            self.click_relative(0.26, 0.32)
            self.sleep(1)
            # 149/151 实测行主体 y≈0.83-0.87 c(0.537,0.845)：旧框 (0.44,0.7,0.54,0.78) 全偏恒空，
            # 「点寄养位→确定」子流程不可达（2026-12 真实素材复核修复）
            if res := self.ocr(match="结界寄养", box=self.box_of_screen(0.40, 0.79, 0.70, 0.90)):
                self.log_info(f"OCR result: {res}")
                self.log_info(f"找到{res}")
                self.sleep(1)
                self.click_relative(0.84,0.84,after_sleep=1)
                if self.ocr_and_click(['确定', '确认'],box=self.box_of_screen(0.51, 0.53, 0.67, 0.67),time_out=6):
                    self.log_info(f"确定")
                    self.sleep(0.5)
            else:
                self.log_info("该卡没有上四星")
            # 旧版 X 实测渲染在 (0.9245-0.9703, 0.1148-0.1944)，旧框右缘 0.95 会把 X 切成半截匹配不到
            if not self.wait_click_feature('Cancel_Old', threshold=0.7,
                                box=self.box_of_screen(0.88, 0.08, 1.0, 0.24),
                                raise_if_not_found=False, time_out=6, after_sleep=1):
                self.log_warning("找不到Cancel_Old")
                return False
        else:
            self.log_warning("找不到结界寄养")
            return False
        self.info_set("步骤", "回到结界")
        return True

    def KekkaiUtilize(self):
        if not self.wait_click_feature('Kekkai_Utilize', threshold=0.7,
                                       box=self.box_of_screen(0.43, 0.36, 0.53, 0.6),
                                       raise_if_not_found=False, time_out=6, after_sleep=1):
            # 140 实测该模板 0.766 余量紧（动态达摩/花瓣遮挡旗帜会掉下阈值），OCR「式神育」兜底
            if not self.ocr_and_click(['式神育'], box=self.box_of_screen(0.43, 0.36, 0.53, 0.6), time_out=3):
                self.log_warning("没有进入寄养")
                return False


        if text := self.ocr_and_click(['智能','放入'],2,
                                  box=self.box_of_screen(0.89, 0.69, 0.94, 0.78), time_out=3):
            self.sleep(1)
            self.log_info("式神经验已满 切换式神")
            self.log_info(f"OCR: {text}")
        if self.wait_click_feature('Utilize_Select', threshold=0.8,
                                    box=self.box_of_screen(0.87, 0.04, 0.98, 0.24),
                                    raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("找到Utilize_Select")
        else:
            self.log_info("未找到式神放置入口（可能寄养未开放），返回")
            self.sleep(1)
            self.click_rect_random((0.02, 0.04, 0.05, 0.09))
            return True

        tabs = ['好友', '跨区'] if self.config.get("UtilizeConfig", "好友优先") == "好友优先" else ['跨区', '好友']

        for tab in tabs:
                if not self.ocr_and_click(tab, box=self.box_of_screen(0.17, 0.15, 0.35, 0.22)):
                    self.log_warning(f"找不到「{tab}」页签，尝试下一个")
                    continue

                self.log_info(f"切换到 {tab} 标签")

                # 根据用户配置生成检测列表（同卡种内6星优先）
                priority = self.config.get("UtilizeRule", "太鼓优先")
                detect = self.config.get("UtilizeTarget", "都检测")

                if detect == "只检测斗鱼":
                    feature_list = ['Douyu_6', 'Douyu']
                elif detect == "只检测太鼓":
                    feature_list = ['Shop_Kaiko_6', 'Shop_Kaiko']
                elif priority == "斗鱼优先":
                    feature_list = ['Douyu_6', 'Douyu', 'Shop_Kaiko_6', 'Shop_Kaiko']
                else:  # 太鼓优先
                    feature_list = ['Shop_Kaiko_6', 'Shop_Kaiko', 'Douyu_6', 'Douyu']

                found_kaiko = False

                for attempt in range(4):  # 最多尝试 4 次，未找到则下拉刷新
                    # 一次性查找所有目标特征，按优先级排序
                    self.sleep(1)
                    if res := self.find_feature(feature_list, threshold=0.8,
                                                box=self.B('DKekkaiUtilize_Box')):
                        # 按 feature_list 的优先级排序（索引越小越优先）
                        priority_map = {f: i for i, f in enumerate(feature_list)}
                        res_sorted = sorted(res, key=lambda b: priority_map.get(b.name, 99))
                        best = res_sorted[0]
                        self.click(best, after_sleep=1)
                        self.info_set("步骤", f"找到 {best.name}")
                        found_kaiko = True
                        break
                    else:
                        self.log_warning(f"未找到目标卡片，第{attempt+1}次尝试，下拉刷新")
                        self._swipe(0.45, 0.82, 0.45, 0.24, 1)

                if found_kaiko:
                    if self.ocr_and_click(['进入', '结界'], box=self.box_of_screen(0.61, 0.74, 0.76, 0.82)):
                        if self.wait_ocr(match=re.compile('式神'), box=self.box_of_screen(0,0,0.2,0.2),
                                         time_out=6):
                            self.log_info("进入寄养页面")
                            self.sleep(2)
                            self.click_relative(0.16, 0.8)
                            if self.ocr_and_click('确定', 1, box=self.box_of_screen(0.51, 0.7, 0.64, 0.81)):
                                self.log_info("成功寄养")
                                self.click_relative(0.04, 0.07, after_sleep=0.5)

                                if not self.wait_click_feature('Back', threshold=0.7,
                                    box=self.B('Home_Button'),
                                    raise_if_not_found=False, time_out=6, after_sleep=1):
                                    self.log_warning("找不到Home_Button")
                                self.info_set("步骤", "返回自己的结界")
                        else:
                            self.log_info("没有进入寄养页面")
                    break  # 找到并处理完就退出 tab 循环
                else:
                    self.log_warning(f"{tab} 标签下未找到可寄养的好友")
        return True
