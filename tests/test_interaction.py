"""Input-stage decoding and stale-card/plant protection without a game process."""
import struct
import unittest
from unittest.mock import Mock, patch
from test_state import Fixture, put
import interaction
import guidance
from pvz import Controller, PvZError

class InteractionTests(unittest.TestCase):
    def fixture(self,scene=2,index=2400,tutorial=0):
        f=Fixture();f.app.extend(bytearray(0xa00-len(f.app)))
        put(f.app,0x920,scene);put(f.app,0x974,index,'i');put(f.b,0x559c,tutorial)
        put(f.b,0x5568,5);put(f.app,0x950,0)
        return f
    def test_chinese_dialogue_and_control_tags(self):
        f=self.fixture();text='你好，我的邻居！{SCREAM}';data=text.encode('utf-16le')
        f.mem.blocks[0x700000]=bytearray(data);put(f.app,0x97c,0x700000)
        put(f.app,0x98c,len(text));put(f.app,0x990,len(text))
        ctx=interaction.read(f.mem,f.APP,f.BOARD)
        self.assertEqual(ctx['dialogue']['text'],'你好，我的邻居！')
        self.assertEqual(ctx['dialogue']['raw_text'],text)
        h=guidance.hints(dict(scene=2,board_epoch=9,interaction=ctx))
        self.assertEqual(h['example']['arguments'],dict(expected_board_epoch=9,expected_message_index=2400))
    def test_shovel_transition_and_combat_availability(self):
        for state in (15,16,17):
            f=self.fixture(index=-1,tutorial=state);ctx=interaction.read(f.mem,f.APP,f.BOARD)
            self.assertEqual(ctx['phase'],'shovel_tutorial');self.assertTrue(ctx['shovel']['available'])
        f=self.fixture(index=-1,tutorial=18);self.assertEqual(interaction.read(f.mem,f.APP,f.BOARD)['phase'],'intro')
        put(f.app,0x920,3);ctx=interaction.read(f.mem,f.APP,f.BOARD)
        self.assertTrue(ctx['conveyor']);self.assertFalse(ctx['shovel']['available'])
        self.assertNotIn('pvz_shovel',guidance.hints(dict(scene=3,interaction=ctx))['next_actions'])
    def test_preparation_phase_prioritizes_dialogue_and_shovel_over_chooser(self):
        self.assertEqual(interaction.preparation_phase(207,0,True),'dialogue')
        self.assertEqual(interaction.preparation_phase(-1,15,True),'shovel_tutorial')
        self.assertEqual(interaction.preparation_phase(-1,0,True),'seed_selection')
        self.assertEqual(interaction.preparation_phase(-1,0,False),'intro')
    def test_native_preparation_pause_is_not_reported_as_intro(self):
        h=guidance.hints(dict(scene=2,interaction=dict(phase='intro',native_paused=True)))
        self.assertEqual(h['phase'],'native_pause')
        self.assertEqual(h['next_actions'],['pvz_status'])
    def test_corrupt_dialogue_bounds_rejected(self):
        f=self.fixture();put(f.app,0x98c,4097);put(f.app,0x990,8192)
        with self.assertRaises(ValueError):interaction.read(f.mem,f.APP,f.BOARD)
    def test_card_revision_changes_with_time_and_compaction(self):
        f=Fixture();a=f.decode()['cards_revision'];put(f.b,0x5584,1401)
        b=f.decode()['cards_revision'];self.assertNotEqual(a,b)
        put(f.bank,0x28+0x34,1);self.assertNotEqual(b,f.decode()['cards_revision'])
    def test_empty_packet_is_not_selectable(self):
        f=Fixture();put(f.bank,0x28+0x34,-1,'i');card=f.decode()['cards'][0]
        self.assertEqual(card['name'],'EMPTY');self.assertFalse(card['occupied']);self.assertFalse(card['selectable_flag'])
    def test_help_does_not_require_game_configuration(self):
        self.assertIn('workflow',Controller().execute('help',{}))
    def test_seed_help_example_contains_type_ids_and_correct_count(self):
        h=guidance.hints(dict(scene=2,board_epoch=3,interaction=dict(phase='intro'),
            seed_selection=dict(required_count=2,available_seeds=[dict(type=0),dict(type=1),dict(type=3)])))
        self.assertEqual(h['phase'],'seed_selection')
        self.assertEqual(h['example']['arguments'],dict(expected_board_epoch=3,seeds=[0,1]))
    def test_status_returns_seed_choices_without_pausing(self):
        c=Controller()
        c.mailbox=Mock(return_value=dict(board=0x10000,epoch=3,app_heartbeat=12))
        scene=dict(code=2,board_epoch=3,choosing_seeds=True)
        ctx=dict(phase='seed_selection',input_required=True)
        c._status_unchecked=Mock(side_effect=lambda:dict(scene=scene,interaction=ctx))
        choices=dict(required_count=2,available_seeds=[dict(type=0),dict(type=8)])
        c.seed_choices=Mock(return_value=choices)
        c.pause=Mock()
        with patch('presentation.progress',return_value={}):
            value=c.dispatch('status',{})
            self.assertEqual(value['seed_selection'],choices)
            self.assertEqual(value['interaction']['phase'],'seed_selection')
            self.assertEqual(value['guidance']['phase'],'seed_selection')
            self.assertEqual(value['guidance']['next_actions'],['pvz_select_seeds'])
            c.seed_choices.assert_called_once_with()
            c.seed_choices.reset_mock()
            ctx.update(phase='dialogue',input_required=True,dialogue=dict(message_index=207))
            value=c.dispatch('status',{})
            self.assertEqual(value['guidance']['next_actions'],['pvz_continue_dialogue'])
            self.assertNotIn('seed_selection',value)
            c.seed_choices.assert_not_called()
            c.mailbox.return_value.update(request=5,ack=4,command=11)
            ctx.update(phase='seed_selection')
            value=c.dispatch('status',{})
            self.assertEqual(value['guidance']['phase'],'command_pending')
            self.assertEqual(value['pending_command']['request'],5)
            c.seed_choices.assert_not_called()
        c.pause.assert_not_called()
    def test_busy_seed_chooser_waits_without_reporting_intro(self):
        h=guidance.hints(dict(scene=2,interaction=dict(phase='intro'),seed_selection=dict(flight_count=1)))
        self.assertEqual(h['phase'],'seed_selection')
        self.assertEqual(h['next_actions'],['pvz_status'])
        self.assertIsNone(h['example'])
    def test_reward_hint_uses_current_coin_id_then_waits_for_settlement(self):
        s=dict(scene=3,board_epoch=7,coins=[dict(type=7,id='7:coins:10000',collecting=False)])
        h=guidance.hints(s);self.assertEqual(h['next_actions'],['pvz_collect'])
        self.assertEqual(h['example']['arguments']['coin_id'],'7:coins:10000')
        s['coins'][0]['collecting']=True
        self.assertEqual(guidance.hints(s)['next_actions'],['pvz_advance'])

class GuardFixture(Controller):
    def __init__(self,state):self.value=state;self.mem=self;self.commands=[]
    def board(self):return 0x10000,{}
    def check_epoch(self,*args):return 7
    def pause(self):pass
    def state(self):return self.value
    def status(self):return self.value
    def command(self,*args,**kwargs):self.commands.append(args);raise AssertionError('Stale input must never reach native command')

class MutationGuardTests(unittest.TestCase):
    def test_seed_selection_uses_app_command_without_waiting_for_board_pause(self):
        c=GuardFixture(dict(scene=3))
        c.base=0x10000
        c.pause=Mock()
        c.seed_choices=Mock(return_value=dict(required_count=2,supported_mode=True,
            available_seeds=[dict(type=1),dict(type=8)],selected=[],flight_count=0,view_lawn=0))
        c.command=Mock()
        c.write=Mock()
        c.status=Mock(return_value=dict(scene=dict(code=3)))
        result=c.select_seeds(dict(seeds=[8,1]))
        self.assertEqual(result['selected_seeds'],[8,1])
        c.command.assert_called_once_with(12,2,epoch=7)
        c.pause.assert_not_called()
    def test_stale_dialogue_rejected_before_native_call(self):
        c=GuardFixture(dict(mode=0,level=5,interaction=dict(phase='dialogue',dialogue=dict(kind='adventure_intro',message_index=2401))))
        with self.assertRaises(PvZError) as e:c.dispatch('continue_dialogue',dict(expected_message_index=2400))
        self.assertEqual(e.exception.code,'STALE_DIALOGUE');self.assertFalse(c.commands)
    def test_adventure_intro_is_not_limited_by_level(self):
        c=GuardFixture(dict(level=15,interaction=dict(phase='dialogue',dialogue=dict(kind='adventure_intro',message_index=401))))
        c.command=Mock()
        c.dispatch('continue_dialogue',dict(expected_message_index=401))
        c.command.assert_called_once_with(15,401,0,epoch=7)
    def test_purchase_offer_requires_explicit_decline(self):
        c=GuardFixture(dict(level=15,interaction=dict(phase='dialogue',dialogue=dict(kind='purchase_offer',message_index=1503))))
        c.command=Mock()
        with self.assertRaisesRegex(PvZError,'Explicitly choose decline'):
            c.dispatch('continue_dialogue',dict(expected_message_index=1503))
        c.command.assert_not_called()
        c.dispatch('continue_dialogue',dict(expected_message_index=1503,choice='decline'))
        c.command.assert_called_once_with(15,1503,1,epoch=7)
    def test_stale_plant_rejected_before_native_call(self):
        c=GuardFixture(dict(interaction=dict(shovel=dict(available=True)),plants=[]))
        with self.assertRaises(PvZError) as e:c.dispatch('shovel',dict(plant_id='old',row=2,col=6))
        self.assertEqual(e.exception.code,'STALE_ENTITY');self.assertFalse(c.commands)
    def test_stale_cards_rejected_before_native_call(self):
        c=GuardFixture(dict(scene=3,mode=0,seed_bank=dict(kind='conveyor'),cards_revision='current'))
        with self.assertRaises(PvZError) as e:c.dispatch('place_plant',dict(expected_cards_revision='old'))
        self.assertEqual(e.exception.code,'STALE_CARDS');self.assertFalse(c.commands)
    def test_planting_during_dialogue_returns_recovery_hint(self):
        c=GuardFixture(dict(scene=2,guidance=dict(next_actions=['pvz_continue_dialogue'])))
        with self.assertRaises(PvZError) as e:c.dispatch('place_plant',{})
        self.assertEqual(e.exception.code,'NOT_PLAYING')
        self.assertIn('guidance',e.exception.details);self.assertFalse(c.commands)

class TurnTests(unittest.TestCase):
    def fixture(self):
        current=dict(scene=3,board_epoch=7,seed_bank={'kind':'normal'})
        c=GuardFixture(current)
        c.session='fixture:1'
        c.status=Mock(return_value={})
        c.dispatch=Mock()
        params=dict(expected_session_id=c.session,expected_board_epoch=7,duration_ms=8500,speed=1,
                    actions=[dict(type='place_plant',card_slot=1,row=2,col=3),
                             dict(type='place_plant',card_slot=2,row=1,col=3)],
                    commentary=dict(plan='补两路防守，8.5 秒后检查'))
        return c,params
    def test_turn_publishes_caption_and_reuses_snapshots_between_actions(self):
        c,params=self.fixture()
        after_first=dict(c.value,plants=[1])
        after_wait=dict(c.value,plants=[1,2])
        c.dispatch.side_effect=[dict(state=after_first),dict(state=after_wait),dict(state=after_wait,advanced_updates=850)]
        with patch('presentation.set_commentary',return_value={'display_updated':True}) as publish:
            result=c.play_turn(params)
        self.assertEqual(len(result['actions']),2)
        self.assertIs(result['state'],after_wait)
        self.assertIs(c.dispatch.call_args_list[1].kwargs['placement_state'],after_first)
        self.assertEqual(c.dispatch.call_args_list[-1].args[0],'advance')
        publish.assert_called_once_with(params['commentary'],{})
    def test_turn_rejection_does_not_advance_or_reapply_earlier_actions(self):
        c,params=self.fixture()
        c.dispatch.side_effect=[dict(state=c.value,placed=True),PvZError('ILLEGAL_GRID','Grave')]
        result=c.play_turn(params)
        self.assertEqual(c.dispatch.call_count,2)
        self.assertTrue(result['actions'][0]['placed'])
        self.assertEqual(result['actions'][1]['error']['code'],'ILLEGAL_GRID')
        self.assertEqual(result['advanced_updates'],0)
    def test_conveyor_multi_plant_is_rejected_before_any_action(self):
        c,params=self.fixture()
        c.value['seed_bank']['kind']='conveyor'
        with self.assertRaisesRegex(PvZError,'at most one conveyor planting'):
            c.play_turn(params)
        c.dispatch.assert_not_called()

if __name__=='__main__':unittest.main()
