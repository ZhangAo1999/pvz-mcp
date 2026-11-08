"""Save API regression fixtures: temp saves only, no live game access."""
import hashlib, struct, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import pvz

class Fixture(pvz.Controller):
    def __init__(self,path,scene=1,native=5):
        self.path=path;self.scene_code=scene;self.native=native;self.session='fixture'
        self.mem=self;self.base=0x10000;self.M={'admin_events':16};self.admin=0;self.writes=[]
        self.app=0x30000;self.selector=0x40000;self.shown=native;self.dialogs=0;self.commands=[]
    def status(self):return {'scene':{'code':self.scene_code,'board_present':False}}
    def loaded_profile_save(self):return 0x20000,3,self.path,self.path.read_bytes()
    def i32(self,address):
        return {0x2004c:self.native,self.app+0x920:self.scene_code,self.selector+0x14c:self.shown}[address]
    def u32(self,address):
        return {self.app+0x868:0,self.app+0x870:self.selector,self.selector+0xa4:self.app,
                self.app+0x35c:self.dialogs}[address]
    def put(self,address,value):
        self.writes.append((address,value))
        if address==0x2004c:self.native=value
        else:self.admin=value
    def mailbox(self):return {'admin_events':self.admin,'app':self.app}
    def command(self,command):
        self.commands.append(command);self.shown=self.native

class SaveTests(unittest.TestCase):
    def setUp(self):
        discard=Path(r'D:\Temp\Codex\待删除\save-api-tests');discard.mkdir(parents=True,exist_ok=True)
        self.root=Path(tempfile.mkdtemp(dir=str(discard)));self.path=self.root/'user3.dat'
        data=bytearray(892);struct.pack_into('<II',data,0,12,5);self.path.write_bytes(data)
        self.original=bytes(data);self.ctl=Fixture(self.path)
        self.root_patch=patch.object(pvz,'DATA',self.root);self.root_patch.start()
        self.replay=patch.object(pvz.selection,'current',return_value=None);self.replay.start()
    def tearDown(self):
        self.replay.stop();self.root_patch.stop()
        # Keep generated fixture files together for user-managed cleanup.
        pass
    def params(self,level):return dict(level=level,expected_current_level=5,
        expected_save_sha256=hashlib.sha256(self.original).hexdigest())
    def test_read_only(self):
        info=self.ctl.get_save_info()
        self.assertTrue(info['can_edit_progress']);self.assertEqual(info['adventure_stage'],'1-5')
        self.assertEqual(info['save_sha256'],self.params(4)['expected_save_sha256'])
        self.assertEqual(self.ctl.writes,[]);self.assertEqual(self.path.read_bytes(),self.original)
    def test_award_not_editable(self):
        self.ctl.scene_code=5;self.assertFalse(self.ctl.get_save_info()['can_edit_progress'])
        with self.assertRaises(pvz.PvZError) as cm:self.ctl.set_adventure_progress(self.params(4))
        self.assertEqual(cm.exception.code,'MAIN_MENU_REQUIRED');self.assertEqual(self.ctl.writes,[])
    def test_mismatch_not_editable(self):
        self.ctl.native=4;self.assertFalse(self.ctl.get_save_info()['can_edit_progress'])
        with self.assertRaises(pvz.PvZError) as cm:self.ctl.set_adventure_progress(self.params(4))
        self.assertEqual(cm.exception.code,'PROGRESS_CHANGED');self.assertEqual(self.ctl.writes,[])
    def test_changed_hash_rejected(self):
        args=self.params(4);args['expected_save_sha256']='0'*64
        with self.assertRaises(pvz.PvZError) as cm:self.ctl.set_adventure_progress(args)
        self.assertEqual(cm.exception.code,'SAVE_CHANGED');self.assertEqual(self.ctl.writes,[])
    def test_noop_metadata(self):
        result=self.ctl.set_adventure_progress(self.params(5))
        self.assertFalse(result['changed']);self.assertFalse(result['admin_used'])
        self.assertEqual(result['profile_id'],3);self.assertIsNone(result['backup'])
        self.assertEqual(self.ctl.writes,[]);self.assertFalse((self.root/'backup').exists())
        self.assertTrue(result['menu_in_sync']);self.assertEqual(self.ctl.commands,[])
    def test_noop_refreshes_stale_menu_without_rewriting_save(self):
        self.ctl.shown=7
        result=self.ctl.set_adventure_progress(self.params(5))
        self.assertFalse(result['changed'])
        self.assertTrue(result['menu_in_sync'])
        self.assertEqual(self.ctl.commands,[10]);self.assertEqual(self.ctl.writes,[])
    def test_native_dialog_defers_refresh_and_preserves_successful_save(self):
        self.ctl.dialogs=1
        result=self.ctl.set_adventure_progress(self.params(4))
        self.assertTrue(result['changed']);self.assertFalse(result['menu_in_sync'])
        self.assertEqual(result['menu_refresh_error']['code'],'NATIVE_MENU_OPEN')
        self.assertEqual(self.ctl.commands,[]);self.assertEqual(struct.unpack_from('<I',self.path.read_bytes(),4)[0],4)
    def test_edit_preserves_other_bytes_and_backs_up(self):
        result=self.ctl.set_adventure_progress(self.params(4))
        self.assertEqual(Path(result['backup']).read_bytes(),self.original)
        actual=self.path.read_bytes();self.assertEqual(actual[:4],self.original[:4])
        self.assertEqual(actual[8:],self.original[8:]);self.assertEqual(struct.unpack_from('<I',actual,4)[0],4)
        self.assertEqual(self.ctl.native,4);self.assertEqual(self.ctl.admin,1)
        self.assertEqual(result['changed_save_byte_offsets'],[4])
        self.assertTrue(result['menu_in_sync']);self.assertEqual(result['menu_display_level'],4)
        self.assertEqual(self.ctl.commands,[10])

if __name__=='__main__':unittest.main()
