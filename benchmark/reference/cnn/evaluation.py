import torch
import torch.nn as nn
from loss import class_weights, device
from metrics import calculate_metrics

def validate_model(model, testloader):
    model.eval()
    total_correct = [0] * 2
    total_samples = [0] * 2
    total_loss = [0.0] * 2
    total_ce_loss = [0.0] * 2
    all_labels = []
    all_preds = []
    with torch.no_grad():
        for images, labels in testloader:
            images, labels = images.to(device), labels.to(device)
            outputs = model(images)

            if outputs.dim() == 1:
                outputs = outputs.unsqueeze(0)
            
            for i in range(2):
                idxs = labels == i
                class_outputs = outputs[idxs]
                class_labels = labels[idxs]
                if len(class_labels) > 0:
                    class_loss = nn.CrossEntropyLoss()(class_outputs, class_labels)
                    ce_loss = nn.CrossEntropyLoss(weight=class_weights.to(device))(class_outputs, class_labels)
                    total_loss[i] += class_loss.item() * len(class_labels)
                    total_ce_loss[i] += ce_loss.item() * len(class_labels)
            
            _, predicted = torch.max(outputs, 1)
            all_labels.extend(labels.cpu().numpy())
            all_preds.extend(predicted.cpu().numpy())
            
            for i in range(2):
                total_correct[i] += (predicted == labels)[labels == i].sum().item()
                total_samples[i] += (labels == i).sum().item()

    precision, recall, f1, accuracy = calculate_metrics(torch.tensor(all_preds), torch.tensor(all_labels))

    print(f'Validation Accuracy: {sum(total_correct) / sum(total_samples):.4f}')
    for i, label in enumerate(['melanoma', 'non-melanoma']):
        if total_samples[i] > 0:
            print(f'{label.capitalize()} - Accuracy: {total_correct[i] / total_samples[i]:.4f}, Precision: {precision[i]:.4f}, Recall: {recall[i]:.4f}, F1: {f1[i]:.4f}, Local Loss: {total_loss[i]/total_samples[i]:.4f}, CE Loss: {total_ce_loss[i]/total_samples[i]:.4f}')
