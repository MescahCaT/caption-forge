import unittest
from core.output_handler import OutputHandler

class TestOutputHandler(unittest.TestCase):

    def test_generate_filename(self):
        media_path = 'product_image_001.jpg'
        text = '限时优惠 立即抢购'
        result = OutputHandler.generate_filename(media_path, text)
        self.assertEqual(result, 'product_image_001_限时优惠立即抢购.jpg')

    def test_generate_filename_video(self):
        media_path = 'video_clip.avi'
        text = '新品上市'
        result = OutputHandler.generate_filename(media_path, text)
        self.assertEqual(result, 'video_clip_新品上市.mp4')

if __name__ == '__main__':
    unittest.main()
