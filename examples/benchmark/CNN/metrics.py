import numpy as np
from sklearn.metrics import precision_score, recall_score, f1_score

def calculate_metrics(predictions, labels):
    predictions = np.array(predictions)
    labels = np.array(labels)

    precision = precision_score(labels, predictions, average=None, zero_division=0)
    recall = recall_score(labels, predictions, average=None, zero_division=0)
    f1 = f1_score(labels, predictions, average=None, zero_division=0)
    accuracy = np.mean(predictions == labels)

    return precision, recall, f1, accuracy
