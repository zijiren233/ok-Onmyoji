"""狭间暗域每场活动的挑战与奖励记录。"""


class AbyssLedger:
    """逐怪记录以「暗域#卡位」索引，奖励名额按怪物类型统计。"""

    VERSION = 1

    def __init__(self, data=None):
        self.data = data or {'version': self.VERSION, 'monsters': {}, 'slots': {},
                             'p1_done': False}

    def rec(self, key, card_type):
        monsters = self.data['monsters']
        if key not in monsters:
            monsters[key] = {'type': card_type, 'fights': 0, 'dmg': [], 'hp': None,
                             'rw': False, 'stall': 0}
        return monsters[key]

    @property
    def monsters(self):
        return self.data['monsters']

    def slots(self, card_type):
        return self.data['slots'].setdefault(card_type, {})

    def used(self, card_type):
        return int(self.slots(card_type).get('used') or 0)

    def total_slots(self, card_type, quota):
        return int(self.slots(card_type).get('total') or quota)

    def open_slots(self, card_type, quota):
        return max(0, self.total_slots(card_type, quota) - self.used(card_type))

    def fought(self, key, card_type, damage, reward):
        """记录一场挑战。该怪首次占用名额时返回 True。"""
        r = self.rec(key, card_type)
        r['fights'] += 1
        if damage:
            r['dmg'].append(int(damage))
        if reward and not r['rw']:
            r['rw'] = True
            self.slots(card_type)['used'] = self.used(card_type) + 1
            return True
        return False

    @staticmethod
    def total(rec):
        """该怪累计成绩（万）。"""
        return int(sum(rec.get('dmg') or []))

    def set_total(self, card_type, total):
        self.slots(card_type)['total'] = int(total)

    def close_type(self, card_type, quota):
        s = self.slots(card_type)
        s['total'] = s['used'] = self.total_slots(card_type, quota)

    def identity_lost(self, card_type, used):
        """用游戏内的已用名额重建该类型，弃用旧的逐怪记录。"""
        self.data['monsters'] = {k: v for k, v in self.data['monsters'].items()
                                 if v.get('type') != card_type}
        self.data['slots'][card_type] = dict(self.slots(card_type), used=int(used))
