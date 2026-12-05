import os
from PIL import Image
from torch.utils.data import Dataset

class CustomDataset(Dataset):
    def __init__(self, image_folder, transform=None):
        self.image_folder = image_folder
        self.transform = transform
        self.image_paths = []
        self.labels = []
        
        for label in ['melanoma', 'none', 'seborrheic_keratosis']:
            label_folder = os.path.join(image_folder, label)
            for img_file in os.listdir(label_folder):
                img_path = os.path.join(label_folder, img_file)
                self.image_paths.append(img_path)
                # Binary classification: melanoma = 0, non-melanoma = 1
                self.labels.append(0 if label == 'melanoma' else 1)

    def __len__(self):
        return len(self.image_paths)

    def __getitem__(self, idx):
        image_path = self.image_paths[idx]
        image = Image.open(image_path).convert('RGB')  # Open the image with PIL
        label = self.labels[idx]

        if self.transform:
            image = self.transform(image)

        return image, label
