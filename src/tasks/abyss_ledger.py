"""狭间暗域每场活动的挑战与奖励记录。"""


class AbyssLedger:
    """逐怪记录以「暗域#卡位」索引，奖励名额按怪物类型统计。"""

    VERSION = 2
    TYPES = frozenset(('elite', 'general', 'boss'))

    @staticmethod
    def _int(value, default=0):
        if isinstance(value, bool):
            return default
        try:
            value = int(value)
        except (TypeError, ValueError, OverflowError):
            return default
        return max(0, value)

    def __init__(self, data=None):
        self.data = {'version': self.VERSION, 'monsters': {}, 'slots': {}, 'p1_done': False}
        if not isinstance(data, dict):
            return
        monsters = data.get('monsters')
        self.data['p1_done'] = isinstance(monsters, dict) and data.get('p1_done') is True
        self.data['low_hp_round'] = data.get('low_hp_round') is True
        covered = data.get('p1_types')
        if isinstance(covered, list):
            self.data['p1_types'] = [t for t in covered if isinstance(t, str) and t in self.TYPES]
        slots = data.get('slots')
        for key, value in (slots.items() if isinstance(slots, dict) else ()):
            if key not in self.TYPES or not isinstance(value, dict):
                continue
            for field in ('used', 'total'):
                parsed = self._int(value.get(field), None)
                if parsed is not None:
                    self.slots(key)[field] = parsed
        # 第一版把每场伤害向下取整为万。旧记录只能恢复到当时保存的精度。
        damage_unit = 10_000 if data.get('version') == 1 else 1
        for key, value in (monsters.items() if isinstance(monsters, dict) else ()):
            if not isinstance(key, str) or not isinstance(value, dict):
                continue
            card_type = value.get('type')
            if not isinstance(card_type, str) or card_type not in self.TYPES:
                continue
            record = self.rec(key, card_type)
            for field in ('fights', 'stall'):
                record[field] = self._int(value.get(field))
            record['rw'] = value.get('rw') is True
            hp = value.get('hp')
            if type(hp) in (int, float) and 0 <= hp <= 100:
                record['hp'] = hp
            damage = value.get('dmg')
            if isinstance(damage, list):
                record['dmg'] = [n * damage_unit for item in damage if (n := self._int(item)) > 0]
        for card_type in self.TYPES:
            slot = self.slots(card_type)
            if 'used' not in slot:
                slot['used'] = sum(record['rw'] for record in self.monsters.values()
                                   if record['type'] == card_type)
        pending = data.get('pending')
        if isinstance(pending, dict):
            key = pending.get('key')
            target = pending.get('target')
            if (isinstance(key, str) and key in self.monsters and type(pending.get('claim')) is bool and 'target' in pending
                    and (target is None or type(target) is int and target >= 0)):
                saved = {'key': key, 'claim': pending['claim'], 'target': target}
                started, expires = pending.get('started'), pending.get('expires')
                if type(started) is int and type(expires) is int and 0 <= started <= expires:
                    saved.update(started=started, expires=expires)
                confirmed = pending.get('confirmed_score')
                if type(confirmed) is int and confirmed > 0:
                    saved['confirmed_score'] = confirmed
                damage = pending.get('damage')
                if 'damage' in pending and (damage is None or type(damage) is int and damage >= 0):
                    # 旧版可能已把单帧 observed 作为结算伤害保存。同值时恢复结算页再读。
                    saved['damage'] = None if damage and damage == pending.get('observed') else damage
                self.data['pending'] = saved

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
        return self._int(self.slots(card_type).get('used'))

    def total_slots(self, card_type, quota):
        total = self._int(self.slots(card_type).get('total'))
        return total or max(0, int(quota))

    def open_slots(self, card_type, quota):
        return max(0, self.total_slots(card_type, quota) - self.used(card_type))

    def fought(self, key, card_type, damage, reward):
        """记录一场挑战。该怪首次占用名额时返回 True。"""
        r = self.rec(key, card_type)
        r['fights'] += 1
        if not damage:
            r['stall'] += 1
            return False
        r['stall'] = 0
        r['dmg'].append(int(damage))
        if reward and not r['rw']:
            r['rw'] = True
            self.slots(card_type)['used'] = self.used(card_type) + 1
            return True
        return False

    @staticmethod
    def total(rec):
        """该怪已结算的累计伤害点数。"""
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
