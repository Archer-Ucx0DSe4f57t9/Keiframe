"""Retired Chinese template OCR parameters from src/config.py."""

import cv2


OCR_CONFIG = {
    'zh': {
        'yellow': {
            'method': 'hsv',
            'h_min': 21, 'h_max': 35,
            's_min': 50, 'v_min': 50,
            'thresh': 110,
            'morph_op': None
        },
        'green': {
            'method': 'green_minus_red',
            'tophat': 3,
            'thresh': 30,
            'morph_op': (cv2.MORPH_ERODE, 2),
            'normalize': True
        },
        'blue': {
            'method': 'blue_channel',
            'tophat': 4,
            'thresh': 29,
            'morph_op': (cv2.MORPH_ERODE, 2)
        },
        'orange': {
            'method': 'red_minus_blue',
            'tophat': 3,
            'thresh': 41,
            'morph_op': (cv2.MORPH_ERODE, 1)
        }
    }
}
