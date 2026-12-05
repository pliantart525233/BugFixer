import torch
import torch.nn as nn
from loss import class_weights, device
from metrics import calculate_metrics
from tqdm import tqdm

def train_model(model, trainloader, criterion, optimizer, scheduler, epochs=100):
    for epoch in range(epochs):
        model.eval()
        running_loss = 0.0
        total_correct = [0] * 2
        total_samples = [0] * 2
        total_loss = [0.0] * 2
        total_ce_loss = [0.0] * 2
        all_labels = []
        all_preds = []

        # Progress bar for training
        for images, labels in tqdm(trainloader, desc=f'Epoch {epoch+1}/{epochs}'):
            images, labels = images.to(device), labels.to(device)
            optimizer.zero_grad()
            outputs = model(images)
            
            loss = criterion(outputs, labels)
            loss.backward()
            optimizer.step()
            
            running_loss += loss.item()

            # Calculate and track local loss and CE loss
            for i in range(2):
                idxs = labels == i
                class_outputs = outputs[idxs]
                class_labels = labels[idxs]
                if len(class_outputs) > 0:
                    class_loss = criterion(class_outputs, class_labels)
                    ce_loss = nn.CrossEntropyLoss(weight=class_weights.to(device))(class_outputs, class_labels)
                    total_loss[i] += class_loss.item() * len(class_labels)
                    total_ce_loss[i] += ce_loss.item() * len(class_labels)

            # Collect predictions for metric calculations
            _, predicted = torch.max(outputs, 1)
            all_labels.extend(labels.cpu().numpy())
            all_preds.extend(predicted.cpu().numpy())
            
            for i in range(2):
                total_correct[i] += (predicted == labels)[labels == i].sum().item()
                total_samples[i] += (labels == i).sum().item()

        # Scheduler step
        for _ in trainloader:
            scheduler.step()

        # Calculate metrics for each class
        precision, recall, f1, accuracy = calculate_metrics(all_preds, all_labels)

        print(f'Epoch [{epoch+1}/{epochs}], Loss: {running_loss/len(trainloader):.4f}')
        for i, label in enumerate(['melanoma', 'non-melanoma']):
            if total_samples[i] > 0:
                print(f'{label.capitalize()} - Training Accuracy: {total_correct[i] / total_samples[i]:.4f}, Precision: {precision[i]:.4f}, Recall: {recall[i]:.4f}, F1: {f1[i]:.4f}, Local Loss: {total_loss[i]/total_samples[i]:.4f}, CE Loss: {total_ce_loss[i]/total_samples[i]:.4f}')
            else:
                print(f'No training samples for class {label}')
